package main

import (
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

const textEvent = "data: {\"choices\":[{\"index\":0,\"delta\":{\"content\":\"hi\"}}]}\n\n"
const finishEvent = "data: {\"choices\":[{\"index\":0,\"delta\":{},\"finish_reason\":\"stop\"}]}\n\n"
const doneEvent = "data: [DONE]\n\n"
const fullStream = textEvent + finishEvent + doneEvent

func TestStreamContract(t *testing.T) {
	cases := []struct {
		name, body, outcome string
		protocol, delivery  bool
		first               int
	}{
		{"normal", fullStream, "complete", true, true, 1},
		{"spacing_and_field_order", "data:{\"choices\": [{\"finish_reason\": \"stop\", \"delta\": {\"content\": \"hi\"}}]}\n\n" + doneEvent, "complete", true, true, 1},
		{"multiline_event", "data: {\"choices\":\ndata: [{\"delta\":{\"content\":\"hi\"}}]}\n\n" + finishEvent + doneEvent, "complete", true, true, 1},
		{"CRLF", strings.ReplaceAll(fullStream, "\n", "\r\n"), "complete", true, true, 1},
		{"CR", strings.ReplaceAll(fullStream, "\n", "\r"), "complete", true, true, 1},
		{"BOM_and_heartbeat", "\ufeff: heartbeat\n\nid: 1\nevent: message\n" + fullStream, "complete", true, true, 1},
		{"usage_after_finish", textEvent + finishEvent + "data: {\"choices\":[],\"usage\":{\"total_tokens\":2}}\n\n" + doneEvent, "complete", true, true, 1},
		{"null_error", textEvent + "data: {\"error\":null}\n\n" + finishEvent + doneEvent, "complete", true, true, 1},
		{"empty_body", "", "incomplete_stream", false, false, 0},
		{"role_only", "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\",\"content\":\"\"}}]}\n\n" + finishEvent + doneEvent, "no_text", true, false, 0},
		{"reasoning_only", "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"thinking\"}}]}\n\n" + finishEvent + doneEvent, "no_text", true, false, 0},
		{"null_tools", textEvent + "data: {\"choices\":[{\"delta\":{\"tool_calls\":null}}]}\n\n" + finishEvent + doneEvent, "complete", true, true, 1},
		{"empty_tools", textEvent + "data: {\"choices\":[{\"delta\":{\"tool_calls\":[]}}]}\n\n" + finishEvent + doneEvent, "complete", true, true, 1},
		{"tools_not_text_contract", textEvent + "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":0,\"id\":\"call1\"}]},\"finish_reason\":\"tool_calls\"}]}\n\n" + doneEvent, "finish_tool_calls", true, false, 1},
		{"length_truncation", textEvent + strings.Replace(finishEvent, "stop", "length", 1) + doneEvent, "finish_length", true, false, 1},
		{"content_filter", textEvent + strings.Replace(finishEvent, "stop", "content_filter", 1) + doneEvent, "finish_content_filter", true, false, 1},
		{"missing_finish", textEvent + doneEvent, "missing_finish_reason", true, false, 1},
		{"missing_done", textEvent + finishEvent, "incomplete_stream", false, false, 1},
		{"DONE_without_blank_line", textEvent + finishEvent + "data: [DONE]\n", "incomplete_stream", false, false, 1},
		{"DONE_without_line_end", textEvent + finishEvent + "data: [DONE]", "incomplete_stream", false, false, 1},
		{"unframed_first_event", "data: {\"choices\":[{\"delta\":{\"content\":\"hi\"}}]}", "incomplete_stream", false, false, 0},
		{"bad_json", textEvent + "data: {invalid\n\n" + finishEvent + doneEvent, "bad_json", false, false, 1},
		{"null_JSON", "data: null\n\n" + fullStream, "bad_json", false, false, 1},
		{"error_object", textEvent + "data: {\"error\":{\"message\":\"failed\"}}\n\n" + doneEvent, "stream_error", false, false, 1},
		{"named_error_event", textEvent + "event: error\ndata: {}\n\n" + doneEvent, "stream_error", false, false, 1},
		{"text_after_finish", textEvent + finishEvent + textEvent + doneEvent, "content_after_finish", false, false, 1},
		{"multiple_choices", "data: {\"choices\":[{},{}]}\n\n" + doneEvent, "unsupported_choices", false, false, 0},
		{"other_choice_index", strings.Replace(fullStream, "\"index\":0", "\"index\":1", 1), "unsupported_choices", false, false, 1},
		{"event_size_limit", "data: " + strings.Repeat("x", maxEventBytes/2) + "\ndata: " + strings.Repeat("x", maxEventBytes/2) + "\n\n", "event_too_large", false, false, 0},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			n := 0
			got := judgeStream(strings.NewReader(c.body), func() { n++ })
			if got.Outcome != c.outcome || got.ProtocolComplete != c.protocol || got.DeliveryComplete != c.delivery || n != c.first {
				t.Fatalf("got %+v first=%d; want %+v", got, n, c)
			}
		})
	}
}

type brokenReader struct{}

func (brokenReader) Read([]byte) (int, error) { return 0, errors.New("broken stream") }
func TestReadError(t *testing.T) {
	got := judgeStream(io.MultiReader(strings.NewReader(textEvent), brokenReader{}), func() {})
	if got.Outcome != "read_error" || got.ProtocolComplete {
		t.Fatal(got)
	}
}
func TestDONEEndsWithoutWaitingEOF(t *testing.T) {
	r, w := io.Pipe()
	defer r.Close()
	defer w.Close()
	go func() { _, _ = io.WriteString(w, fullStream) }()
	ch := make(chan streamResult, 1)
	go func() { ch <- judgeStream(r, func() {}) }()
	select {
	case got := <-ch:
		if !got.DeliveryComplete {
			t.Fatal(got)
		}
	case <-time.After(time.Second):
		t.Fatal("waited for EOF after protocol end")
	}
}
func TestJSONContract(t *testing.T) {
	for _, c := range []struct{ body, want string }{
		{`{"choices":[{"message":{"content":"hi"},"finish_reason":"stop"}]}`, "complete"},
		{`{"choices":[{"message":{"content":"hi"},"finish_reason":"length"}]}`, "finish_length"},
		{`{"choices":[{"message":{"content":"hi"}}]}`, "missing_finish_reason"},
		{`{"choices":[{"message":{"content":""},"finish_reason":"stop"}]}`, "no_text"},
		{`{"error":{"message":"failed"}}`, "response_error"},
		{`{} {}`, "bad_json"},
	} {
		if got := judgeJSON(strings.NewReader(c.body)); got.Outcome != c.want {
			t.Fatalf("%s: %+v", c.body, got)
		}
	}
}
func baseConfig() config {
	return config{URL: "http://example.invalid/v1/chat/completions", Rate: 10, Concurrency: 1, KiB: 1, MaxInflight: 10, Duration: time.Second, Timeout: time.Second, MaxStartLag: time.Second, Stream: true}
}
func TestHalfOpenSchedule(t *testing.T) {
	c := baseConfig()
	c.Rate = 20
	c.Duration = 10 * time.Second
	if n := plannedCount(c); n != 200 {
		t.Fatal(n)
	}
	if scheduleOffset(199, 20) >= c.Duration {
		t.Fatal("end included")
	}
	c.Rate = 3
	c.Duration = 1500 * time.Millisecond
	if plannedCount(c) != 5 {
		t.Fatal("fractional window")
	}
}
func TestInvalidConfig(t *testing.T) {
	for _, change := range []func(*config){func(c *config) { c.Rate = -1 }, func(c *config) { c.Duration = 0 }, func(c *config) { c.MaxInflight = 0 }, func(c *config) { c.URL = "file:///tmp/test" }, func(c *config) { c.Stream = false; c.FirstLimit = time.Second }, func(c *config) { c.Rate = 0; c.Concurrency = 11 }} {
		c := baseConfig()
		change(&c)
		if c.validate() == nil {
			t.Fatal(c)
		}
	}
}
func TestNoSamplesAreNull(t *testing.T) {
	d := describe(nil)
	if d.N != 0 || d.P50 != nil || d.P99 != nil {
		t.Fatal(d)
	}
}
func TestNearestRank(t *testing.T) {
	d := describe([]float64{4, 1, 3, 2})
	if *d.P50 != 2 || *d.P99 != 4 {
		t.Fatal(d)
	}
}
func TestLatencyAndDenominators(t *testing.T) {
	c := baseConfig()
	c.FirstLimit = 100 * time.Millisecond
	c.CompletionLimit = 500 * time.Millisecond
	rows := []record{
		{ID: 0, PlannedMS: 0, StartedMS: ptr(10), FirstTextMS: ptr(80), TerminalMS: 200, streamResult: streamResult{true, true, "complete"}},
		{ID: 1, PlannedMS: 100, StartedMS: ptr(120), FirstTextMS: ptr(300), TerminalMS: 1200, streamResult: streamResult{true, true, "complete"}},
		{ID: 2, PlannedMS: 200, StartedMS: ptr(210), FirstTextMS: ptr(250), TerminalMS: 900, streamResult: streamResult{false, false, "incomplete_stream"}},
		{ID: 3, PlannedMS: 300, TerminalMS: 400, streamResult: streamResult{Outcome: "generator_inflight_limit"}},
	}
	for i := range rows {
		if rows[i].StartedMS != nil {
			rows[i].Timely = meetsLatency(rows[i], c)
		}
	}
	r := summarize(rows, c, 1500*time.Millisecond)
	for key, want := range map[string]int{"planned": 4, "started": 3, "not_started": 1, "delivery_complete": 2, "delivery_failed": 1, "latency_pass": 1, "terminal_in_window": 2, "delivery_complete_in_window": 1} {
		if r.Counts[key] != want {
			t.Errorf("%s: %d != %d", key, r.Counts[key], want)
		}
	}
	if r.LoadValid || r.Latencies["first_text_from_planned_observed"].N != 3 || *r.Rates["delivery_complete_full_run"] != 2/1.5 || *r.Rates["delivery_complete_in_arrival_window"] != 1 || r.Windows["drain"] != .5 {
		t.Fatal(r)
	}
}
func TestNoConfiguredThresholdDoesNotPass(t *testing.T) {
	c := baseConfig()
	r := record{streamResult: streamResult{DeliveryComplete: true}}
	if meetsLatency(r, c) != nil {
		t.Fatal("unconfigured threshold")
	}
	out := summarize(nil, c, time.Second)
	if out.Rates["latency_pass_in_arrival_window"] != nil {
		t.Fatal(out)
	}
}
func TestFailureCannotPassLatency(t *testing.T) {
	c := baseConfig()
	c.FirstLimit = time.Second
	r := record{FirstTextMS: ptr(10), TerminalMS: 50}
	if *meetsLatency(r, c) {
		t.Fatal("partial failed request passed")
	}
}

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestRequestCapturesFirstTextEvenWhenLaterIncomplete(t *testing.T) {
	c := baseConfig()
	cl := &http.Client{Transport: roundTrip(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Header: http.Header{"Content-Type": []string{"text/event-stream"}}, Body: io.NopCloser(strings.NewReader(textEvent))}, nil
	})}
	now := time.Now()
	r := request(c, cl, nil, 0, now, now, now)
	if r.FirstTextMS == nil || r.DeliveryComplete || r.Outcome != "incomplete_stream" {
		t.Fatal(r)
	}
}
func TestRequestDeadlineIncludesScheduleDelay(t *testing.T) {
	c := baseConfig()
	c.Timeout = 10 * time.Millisecond
	cl := &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) { <-r.Context().Done(); return nil, r.Context().Err() })}
	now := time.Now()
	r := request(c, cl, nil, 0, now.Add(-time.Second), now.Add(-time.Second), now)
	if r.Outcome != "timeout" || r.FirstTextMS != nil {
		t.Fatal(r)
	}
}
func TestHTTPStatusAndContentType(t *testing.T) {
	for _, tc := range []struct {
		status   int
		ct, want string
	}{{429, "application/json", "http_429"}, {200, "application/json", "unexpected_content_type"}, {200, "text/event-stream; charset=utf-8", "complete"}} {
		c := baseConfig()
		cl := &http.Client{Transport: roundTrip(func(*http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: tc.status, Header: http.Header{"Content-Type": []string{tc.ct}}, Body: io.NopCloser(strings.NewReader(fullStream))}, nil
		})}
		now := time.Now()
		r := request(c, cl, nil, 0, now, now, now)
		if r.Outcome != tc.want {
			t.Fatal(r)
		}
	}
}
func TestOpenLoopGeneratorLimitIsVisible(t *testing.T) {
	c := baseConfig()
	c.Rate = 100
	c.Duration = 100 * time.Millisecond
	c.MaxInflight = 1
	c.Timeout = time.Second
	cl := &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		time.Sleep(150 * time.Millisecond)
		return &http.Response{StatusCode: 200, Header: http.Header{"Content-Type": []string{"text/event-stream"}}, Body: io.NopCloser(strings.NewReader(fullStream))}, nil
	})}
	out, _ := run(c, cl)
	if out.Counts["planned"] != 10 || out.Counts["not_started"] == 0 || out.LoadValid || out.Counts["started"]+out.Counts["not_started"] != 10 {
		t.Fatal(out)
	}
}
