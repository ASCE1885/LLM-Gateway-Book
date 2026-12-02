// 教学压测客户端：开环 / 闭环、完整 SSE 事件、单 choice 文本完成契约。
// schema 2 与历史结果分开保存；没有时延门槛时不宣称 SLO 达标。
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"math"
	"mime"
	"net/http"
	"net/url"
	"os"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"
)

type config struct {
	URL                                                         string
	Rate, Concurrency, KiB, MaxInflight                         int
	Duration, Timeout, MaxStartLag, FirstLimit, CompletionLimit time.Duration
	Stream                                                      bool
}

func (c config) validate() error {
	u, err := url.Parse(c.URL)
	if err != nil || u.Host == "" || (u.Scheme != "http" && u.Scheme != "https") {
		return fmt.Errorf("url 必须是 HTTP(S) 地址")
	}
	if c.Rate < 0 || c.Rate > 1000000 || c.Concurrency < 1 || c.KiB < 1 || c.KiB > 16384 || c.MaxInflight < 1 {
		return fmt.Errorf("非法速率、并发、请求体或在途上限")
	}
	if c.Duration <= 0 || c.Duration > 24*time.Hour || c.Timeout <= 0 || c.MaxStartLag <= 0 || c.FirstLimit < 0 || c.CompletionLimit < 0 {
		return fmt.Errorf("非法时间参数")
	}
	if c.Rate == 0 && c.Concurrency > c.MaxInflight {
		return fmt.Errorf("闭环并发不能超过 max-inflight")
	}
	if !c.Stream && c.FirstLimit > 0 {
		return fmt.Errorf("非流式响应不支持首内容门槛")
	}
	if c.Rate > 0 && math.Ceil(c.Duration.Seconds()*float64(c.Rate)) > 10000000 {
		return fmt.Errorf("教学实现最多记录一千万次计划到达")
	}
	return nil
}
func scheduleOffset(i, rate int) time.Duration {
	return time.Duration(int64(i) * int64(time.Second) / int64(rate))
}
func plannedCount(c config) int { return int(math.Ceil(c.Duration.Seconds() * float64(c.Rate))) }

func request(c config, cl *http.Client, body []byte, id int, origin, scheduled, started time.Time) record {
	r := record{ID: id, PlannedMS: milliseconds(scheduled.Sub(origin)), StartedMS: ptr(milliseconds(started.Sub(origin)))}
	ctx, cancel := context.WithDeadline(context.Background(), scheduled.Add(c.Timeout))
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", c.URL, bytes.NewReader(body))
	if err != nil {
		r.Outcome = "request_error"
	} else {
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer sk-bench")
		resp, e := cl.Do(req)
		if e != nil {
			r.Outcome = "transport_error"
			if errors.Is(e, context.DeadlineExceeded) {
				r.Outcome = "timeout"
			}
		} else {
			r.HeadersMS = ptr(milliseconds(time.Since(origin)))
			if resp.StatusCode != http.StatusOK {
				r.Outcome = fmt.Sprintf("http_%d", resp.StatusCode)
			} else if c.Stream {
				media, _, _ := mime.ParseMediaType(resp.Header.Get("Content-Type"))
				if media != "text/event-stream" {
					r.Outcome = "unexpected_content_type"
				} else {
					r.streamResult = judgeStream(resp.Body, func() { r.FirstTextMS = ptr(milliseconds(time.Since(origin))) })
				}
			} else {
				r.streamResult = judgeJSON(resp.Body)
			}
			resp.Body.Close()
			if ctx.Err() != nil && !r.ProtocolComplete {
				r.Outcome = "timeout"
			}
		}
	}
	r.TerminalMS = milliseconds(time.Since(origin))
	r.Timely = meetsLatency(r, c)
	return r
}

func run(c config, cl *http.Client) (report, []record) {
	body, _ := json.Marshal(map[string]any{"model": "bench", "stream": c.Stream, "messages": []map[string]string{{"role": "user", "content": strings.Repeat("x", c.KiB*1024)}}})
	origin := time.Now()
	end := origin.Add(c.Duration)
	rows := []record{}
	var mu sync.Mutex
	var wg sync.WaitGroup
	add := func(r record) { mu.Lock(); rows = append(rows, r); mu.Unlock() }
	if c.Rate > 0 {
		slots := make(chan struct{}, c.MaxInflight)
		for i, n := 0, plannedCount(c); i < n; i++ {
			scheduled := origin.Add(scheduleOffset(i, c.Rate))
			time.Sleep(time.Until(scheduled))
			started := time.Now()
			skipped := ""
			if !started.Before(end) || started.Sub(scheduled) > c.MaxStartLag {
				skipped = "missed_schedule"
			} else {
				select {
				case slots <- struct{}{}:
				default:
					skipped = "generator_inflight_limit"
				}
			}
			if skipped != "" {
				add(record{ID: i, PlannedMS: milliseconds(scheduled.Sub(origin)), TerminalMS: milliseconds(time.Since(origin)), streamResult: streamResult{Outcome: skipped}})
				continue
			}
			wg.Add(1)
			go func(id int, t time.Time) {
				defer wg.Done()
				defer func() { <-slots }()
				actual := time.Now()
				if !actual.Before(end) || actual.Sub(t) > c.MaxStartLag {
					add(record{ID: id, PlannedMS: milliseconds(t.Sub(origin)), TerminalMS: milliseconds(actual.Sub(origin)), streamResult: streamResult{Outcome: "missed_schedule"}})
					return
				}
				add(request(c, cl, body, id, origin, t, actual))
			}(i, scheduled)
		}
	} else {
		next := 0
		for i := 0; i < c.Concurrency; i++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for {
					started := time.Now()
					if !started.Before(end) {
						return
					}
					mu.Lock()
					id := next
					next++
					mu.Unlock()
					add(request(c, cl, body, id, origin, started, started))
				}
			}()
		}
	}
	time.Sleep(time.Until(end))
	wg.Wait()
	elapsed := time.Since(origin)
	sort.Slice(rows, func(i, j int) bool { return rows[i].ID < rows[j].ID })
	out := summarize(rows, c, elapsed)
	out.Settings["go_runtime"] = runtime.Version()
	return out, rows
}

func main() {
	var c config
	var samples string
	flag.StringVar(&c.URL, "url", "http://127.0.0.1:9000/v1/chat/completions", "目标地址")
	flag.IntVar(&c.Rate, "rate", 0, "计划每秒到达数；0 为闭环")
	flag.IntVar(&c.Concurrency, "c", 10, "闭环并发数")
	flag.IntVar(&c.KiB, "kb", 1, "Prompt ASCII 字节数，单位 KiB；JSON 包装另计")
	flag.IntVar(&c.MaxInflight, "max-inflight", 10000, "压测器在途上限；开环达到上限计未发起，不等待空位")
	flag.DurationVar(&c.Duration, "d", 10*time.Second, "发起窗口")
	flag.DurationVar(&c.Timeout, "timeout", 120*time.Second, "从计划时刻起的单请求期限")
	flag.DurationVar(&c.MaxStartLag, "max-start-lag", 100*time.Millisecond, "开环最大发起迟到量；超过后记录漏发")
	flag.DurationVar(&c.FirstLimit, "first-limit", 0, "计划时刻到首文本门槛；0 不启用")
	flag.DurationVar(&c.CompletionLimit, "completion-limit", 0, "计划时刻到完整交付门槛；0 不启用")
	flag.BoolVar(&c.Stream, "stream", true, "是否请求流式响应")
	flag.StringVar(&samples, "samples", "", "可选 JSONL 原始记录路径；禁止覆盖已有文件")
	flag.Parse()
	if err := c.validate(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
	var f *os.File
	if samples != "" {
		var err error
		f, err = os.OpenFile(samples, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(2)
		}
		defer f.Close()
	}
	tr := &http.Transport{MaxIdleConnsPerHost: 10000}
	defer tr.CloseIdleConnections()
	out, rows := run(c, &http.Client{Transport: tr})
	if f != nil {
		enc := json.NewEncoder(f)
		for _, r := range rows {
			if err := enc.Encode(r); err != nil {
				fmt.Fprintln(os.Stderr, err)
				os.Exit(1)
			}
		}
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	if err := enc.Encode(out); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
