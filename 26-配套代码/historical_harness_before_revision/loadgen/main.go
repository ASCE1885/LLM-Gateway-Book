// 压测客户端：固定并发（闭环）或固定速率（开环）发送流式请求，统计首个内容分片时间与总耗时。
// 每个 SSE 事件都按 JSON 解析（不依赖字段顺序和空格）。只有“HTTP 200 + 所有事件都是合法 JSON +
// 至少一个非空内容分片 + 没有流内错误 + 以 data: [DONE] 正常结束 + 读取无错误”才计为成功；
// 其余按原因分类计入失败，避免把空响应、断流或残缺 JSON 当成成功、把总耗时当成首 Token。
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"sort"
	"strings"
	"sync"
	"time"
)

func main() {
	url := flag.String("url", "http://127.0.0.1:9000/v1/chat/completions", "")
	conc := flag.Int("c", 10, "并发数（闭环模式）")
	rate := flag.Int("rate", 0, ">0 时使用开环模式：每秒发起的请求数")
	dur := flag.Duration("d", 10*time.Second, "")
	stream := flag.Bool("stream", true, "")
	bodyKB := flag.Int("kb", 1, "请求体大小（KB），模拟长 Prompt")
	flag.Parse()

	prompt := strings.Repeat("x", *bodyKB*1024)
	body := []byte(fmt.Sprintf(`{"model":"bench","stream":%v,"messages":[{"role":"user","content":%q}]}`, *stream, prompt))
	tr := &http.Transport{MaxIdleConnsPerHost: 10000, MaxConnsPerHost: 0}
	cl := &http.Client{Transport: tr, Timeout: 120 * time.Second}

	var mu sync.Mutex
	var ttfts, e2es []float64
	errs := map[string]int{}
	fail := func(kind string) { mu.Lock(); errs[kind]++; mu.Unlock() }
	one := func(scheduled time.Time) {
		req, _ := http.NewRequest("POST", *url, bytes.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer sk-bench")
		resp, err := cl.Do(req)
		if err != nil {
			fail("conn")
			return
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			fail(fmt.Sprintf("http_%d", resp.StatusCode))
			return
		}
		if !*stream {
			var r struct {
				Choices []json.RawMessage `json:"choices"`
				Error   json.RawMessage   `json:"error"`
			}
			if json.NewDecoder(resp.Body).Decode(&r) != nil || len(r.Choices) == 0 || len(r.Error) > 0 {
				fail("bad_body")
				return
			}
			d := time.Since(scheduled).Seconds() * 1000
			mu.Lock()
			ttfts = append(ttfts, d)
			e2es = append(e2es, d)
			mu.Unlock()
			return
		}
		var first time.Duration = -1
		kind := judgeStream(resp.Body, func() { first = time.Since(scheduled) }) // 从“计划发送时刻”算起，避免协同遗漏
		if kind != "" {
			fail(kind)
			return
		}
		mu.Lock()
		ttfts = append(ttfts, first.Seconds()*1000)
		e2es = append(e2es, time.Since(scheduled).Seconds()*1000)
		mu.Unlock()
	}

	start := time.Now()
	var wg sync.WaitGroup
	if *rate > 0 {
		iv := time.Second / time.Duration(*rate)
		for i := 0; ; i++ {
			t := start.Add(time.Duration(i) * iv)
			if t.Sub(start) > *dur {
				break
			}
			time.Sleep(time.Until(t))
			wg.Add(1)
			go func(t time.Time) { defer wg.Done(); one(t) }(t)
		}
	} else {
		for i := 0; i < *conc; i++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for time.Since(start) < *dur {
					one(time.Now())
				}
			}()
		}
	}
	wg.Wait()
	el := time.Since(start).Seconds()
	sort.Float64s(ttfts)
	sort.Float64s(e2es)
	p := func(a []float64, q float64) float64 {
		if len(a) == 0 {
			return 0
		}
		return a[int(q*float64(len(a)-1))]
	}
	nerr, kinds := 0, []string{}
	for k, v := range errs {
		nerr += v
		kinds = append(kinds, fmt.Sprintf("%s:%d", k, v))
	}
	sort.Strings(kinds)
	fmt.Printf("ok=%d err=%d rps=%.0f ttft_p50=%.2f ttft_p99=%.2f e2e_p50=%.2f e2e_p99=%.2f errs=[%s]\n",
		len(ttfts), nerr, float64(len(ttfts))/el, p(ttfts, .5), p(ttfts, .99), p(e2es, .5), p(e2es, .99),
		strings.Join(kinds, ","))
}

// streamEvent 只解析判定需要的字段；字段顺序、空格、多余字段都不影响结果。
type streamEvent struct {
	Choices []struct {
		Delta struct {
			Content          *string         `json:"content"`
			ReasoningContent *string         `json:"reasoning_content"`
			ToolCalls        []toolCallDelta `json:"tool_calls"`
		} `json:"delta"`
	} `json:"choices"`
	Error json.RawMessage `json:"error"`
}

// judgeStream 逐个解析 SSE 事件中的 JSON，返回失败原因；空字符串表示成功。
// 收到首个有实际内容的分片时调用 onFirstContent（只有 role、内容为空的开场分片不算）。
func judgeStream(r io.Reader, onFirstContent func()) string {
	sawContent, done, streamErr, badJSON := false, false, false, false
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		line := sc.Text()
		if !strings.HasPrefix(line, "data:") {
			continue
		}
		data := strings.TrimSpace(line[5:])
		if data == "[DONE]" {
			done = true
			continue
		}
		if done {
			continue // [DONE] 之后的内容不再计入
		}
		var ev streamEvent
		if err := json.Unmarshal([]byte(data), &ev); err != nil {
			badJSON = true // 不完整或非法的 JSON：即使其中出现了 "content" 字样也不算内容
			continue
		}
		if len(ev.Error) > 0 && string(ev.Error) != "null" {
			streamErr = true
		}
		if !sawContent && len(ev.Choices) > 0 {
			d := ev.Choices[0].Delta
			has := (d.Content != nil && *d.Content != "") ||
				(d.ReasoningContent != nil && *d.ReasoningContent != "") ||
				hasToolCallDelta(d.ToolCalls)
			if has {
				sawContent = true
				onFirstContent()
			}
		}
	}
	switch {
	case sc.Err() != nil:
		return "read_error"
	case badJSON:
		return "bad_json"
	case streamErr:
		return "stream_error"
	case !sawContent:
		return "no_content"
	case !done:
		return "incomplete"
	}
	return ""
}

// toolCallDelta 是流式响应里一条工具调用的增量。只有带了编号、函数名或参数片段，才算实际输出；
// 空数组 []、null、只有 index 的占位都不算。
type toolCallDelta struct {
	ID       string `json:"id"`
	Function struct {
		Name      string `json:"name"`
		Arguments string `json:"arguments"`
	} `json:"function"`
}

func hasToolCallDelta(tcs []toolCallDelta) bool {
	for _, tc := range tcs {
		if tc.ID != "" || tc.Function.Name != "" || tc.Function.Arguments != "" {
			return true
		}
	}
	return false
}
