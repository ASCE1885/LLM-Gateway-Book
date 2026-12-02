package main

import (
	"math"
	"sort"
	"time"
)

type record struct {
	ID          int      `json:"id"`
	PlannedMS   float64  `json:"planned_ms"`
	StartedMS   *float64 `json:"started_ms"`
	HeadersMS   *float64 `json:"headers_ms"`
	FirstTextMS *float64 `json:"first_text_ms"`
	TerminalMS  float64  `json:"terminal_ms"`
	streamResult
	Timely *bool `json:"timely"`
}
type distribution struct {
	N   int      `json:"n"`
	P50 *float64 `json:"p50"`
	P99 *float64 `json:"p99"`
}

func describe(v []float64) distribution {
	d := distribution{N: len(v)}
	if len(v) == 0 {
		return d
	}
	sorted := append([]float64(nil), v...)
	sort.Float64s(sorted)
	// nearest-rank；旧结果使用 floor(q*(n-1))，历史数字不重新定义。
	q := func(p float64) *float64 { x := sorted[int(math.Ceil(p*float64(len(sorted))))-1]; return &x }
	d.P50 = q(.5)
	d.P99 = q(.99)
	return d
}
func milliseconds(d time.Duration) float64 { return float64(d) / float64(time.Millisecond) }
func ptr(v float64) *float64               { return &v }
func meetsLatency(r record, c config) *bool {
	if c.FirstLimit <= 0 && c.CompletionLimit <= 0 {
		return nil
	}
	ok := r.DeliveryComplete
	if c.FirstLimit > 0 {
		ok = ok && r.FirstTextMS != nil && *r.FirstTextMS-r.PlannedMS <= milliseconds(c.FirstLimit)
	}
	if c.CompletionLimit > 0 {
		ok = ok && r.TerminalMS-r.PlannedMS <= milliseconds(c.CompletionLimit)
	}
	return &ok
}

type report struct {
	Schema    int                     `json:"schema_version"`
	Contract  string                  `json:"contract"`
	Settings  map[string]any          `json:"settings"`
	Counts    map[string]int          `json:"counts"`
	Outcomes  map[string]int          `json:"outcomes"`
	Windows   map[string]float64      `json:"windows_seconds"`
	Rates     map[string]*float64     `json:"rates_per_second"`
	Latencies map[string]distribution `json:"latencies_ms"`
	LoadValid bool                    `json:"generator_schedule_valid"`
}

func summarize(rows []record, c config, elapsed time.Duration) report {
	counts := map[string]int{"planned": len(rows), "started": 0, "not_started": 0, "protocol_complete": 0, "delivery_complete": 0, "delivery_failed": 0, "started_in_window": 0, "terminal_in_window": 0, "delivery_complete_in_window": 0, "latency_evaluated": 0, "latency_pass": 0, "latency_pass_in_window": 0}
	outcomes := map[string]int{}
	var lag, firstPlanned, firstStarted, terminal, complete []float64
	for _, r := range rows {
		outcomes[r.Outcome]++
		if r.StartedMS == nil {
			counts["not_started"]++
			continue
		}
		counts["started"]++
		if *r.StartedMS < milliseconds(c.Duration) {
			counts["started_in_window"]++
		}
		inside := r.TerminalMS < milliseconds(c.Duration)
		if inside {
			counts["terminal_in_window"]++
		}
		if r.ProtocolComplete {
			counts["protocol_complete"]++
		}
		if r.DeliveryComplete {
			counts["delivery_complete"]++
			complete = append(complete, r.TerminalMS-r.PlannedMS)
			if inside {
				counts["delivery_complete_in_window"]++
			}
		} else {
			counts["delivery_failed"]++
		}
		if r.Timely != nil {
			counts["latency_evaluated"]++
			if *r.Timely {
				counts["latency_pass"]++
				if inside {
					counts["latency_pass_in_window"]++
				}
			}
		}
		lag = append(lag, *r.StartedMS-r.PlannedMS)
		terminal = append(terminal, r.TerminalMS-r.PlannedMS)
		// 先有内容、随后失败的请求也保留首内容样本；同时公开覆盖数量。
		if r.FirstTextMS != nil {
			firstPlanned = append(firstPlanned, *r.FirstTextMS-r.PlannedMS)
			firstStarted = append(firstStarted, *r.FirstTextMS-*r.StartedMS)
		}
	}
	full := math.Max(elapsed.Seconds(), c.Duration.Seconds())
	rates := map[string]*float64{}
	for label, key := range map[string]string{"started_in_arrival_window": "started_in_window", "terminal_in_arrival_window": "terminal_in_window", "delivery_complete_in_arrival_window": "delivery_complete_in_window"} {
		rates[label] = ptr(float64(counts[key]) / c.Duration.Seconds())
	}
	rates["delivery_complete_full_run"] = ptr(float64(counts["delivery_complete"]) / full)
	rates["planned_arrival"] = nil
	if c.Rate > 0 {
		rates["planned_arrival"] = ptr(float64(counts["planned"]) / c.Duration.Seconds())
	}
	rates["latency_pass_in_arrival_window"] = nil
	if c.FirstLimit > 0 || c.CompletionLimit > 0 {
		rates["latency_pass_in_arrival_window"] = ptr(float64(counts["latency_pass_in_window"]) / c.Duration.Seconds())
	}
	return report{Schema: 2, Contract: "single-choice-text-stop-v1", Settings: map[string]any{"url": c.URL, "rate": c.Rate, "concurrency": c.Concurrency, "prompt_kib": c.KiB, "stream": c.Stream, "timeout_ms": milliseconds(c.Timeout), "max_inflight": c.MaxInflight, "max_start_lag_ms": milliseconds(c.MaxStartLag), "first_text_limit_ms": milliseconds(c.FirstLimit), "completion_limit_ms": milliseconds(c.CompletionLimit), "quantile": "nearest-rank"}, Counts: counts, Outcomes: outcomes, Windows: map[string]float64{"arrival": c.Duration.Seconds(), "full_run": full, "drain": math.Max(0, full-c.Duration.Seconds())}, Rates: rates, Latencies: map[string]distribution{"schedule_lag_started": describe(lag), "first_text_from_planned_observed": describe(firstPlanned), "first_text_from_started_observed": describe(firstStarted), "terminal_from_planned_all_started": describe(terminal), "completion_from_planned_delivered": describe(complete)}, LoadValid: counts["not_started"] == 0}
}
