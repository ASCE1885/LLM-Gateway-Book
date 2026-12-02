package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"strings"
)

// 本例契约：单个 choice 的非空文本回答，finish_reason=stop。
// 工具调用、纯推理输出及其他协议需要各自的完成契约，不能只凭 [DONE] 判成功。
type streamResult struct {
	ProtocolComplete bool   `json:"protocol_complete"`
	DeliveryComplete bool   `json:"delivery_complete"`
	Outcome          string `json:"outcome"`
}
type streamEvent struct {
	Choices []struct {
		Index *int `json:"index"`
		Delta struct {
			Content   *string           `json:"content"`
			ToolCalls []json.RawMessage `json:"tool_calls"`
		} `json:"delta"`
		FinishReason *string `json:"finish_reason"`
	} `json:"choices"`
	Error json.RawMessage `json:"error"`
}

const maxEventBytes = 1 << 20

// 支持 LF、CRLF、CR；EOF 的未完成行可读取，但未遇空行不派发事件。
func splitSSELines(data []byte, atEOF bool) (advance int, token []byte, err error) {
	for i, b := range data {
		if b == '\n' {
			return i + 1, data[:i], nil
		}
		if b == '\r' {
			if i+1 == len(data) && !atEOF {
				return 0, nil, nil
			}
			n := i + 1
			if n < len(data) && data[n] == '\n' {
				n++
			}
			return n, data[:i], nil
		}
	}
	if atEOF && len(data) > 0 {
		return len(data), data, nil
	}
	return 0, nil, nil
}

func judgeStream(r io.Reader, onFirstText func()) streamResult {
	sc := bufio.NewScanner(r)
	sc.Split(splitSSELines)
	sc.Buffer(make([]byte, 4096), maxEventBytes+1)
	var data strings.Builder
	eventType := ""
	firstLine, hasData, sawText, sawTools := true, false, false, false
	finish, problem := "", ""
	mark := func(s string) {
		if problem == "" {
			problem = s
		}
	}
	conclude := func(done bool) streamResult {
		out := streamResult{ProtocolComplete: done && problem == ""}
		switch {
		case problem != "":
			out.Outcome = problem
		case !done:
			out.Outcome = "incomplete_stream"
		case finish == "":
			out.Outcome = "missing_finish_reason"
		case finish != "stop":
			out.Outcome = "finish_" + finish
		case sawTools:
			out.Outcome = "unsupported_tool_output"
		case !sawText:
			out.Outcome = "no_text"
		default:
			out.DeliveryComplete = true
			out.Outcome = "complete"
		}
		return out
	}
	for sc.Scan() {
		line := sc.Text()
		if firstLine {
			line = strings.TrimPrefix(line, "\ufeff")
			firstLine = false
		}
		if line == "" {
			if !hasData {
				eventType = ""
				continue
			}
			payload := strings.TrimSuffix(data.String(), "\n")
			if eventType == "error" {
				mark("stream_error")
			}
			if payload == "[DONE]" {
				return conclude(true)
			}
			var ev streamEvent
			if !strings.HasPrefix(strings.TrimSpace(payload), "{") || json.Unmarshal([]byte(payload), &ev) != nil {
				mark("bad_json")
			} else {
				if len(ev.Error) > 0 && string(ev.Error) != "null" {
					mark("stream_error")
				}
				if len(ev.Choices) > 1 {
					mark("unsupported_choices")
				}
				if len(ev.Choices) == 1 {
					c := ev.Choices[0]
					if c.Index != nil && *c.Index != 0 {
						mark("unsupported_choices")
					}
					hasText := c.Delta.Content != nil && *c.Delta.Content != ""
					if finish != "" && (hasText || len(c.Delta.ToolCalls) > 0 || c.FinishReason != nil) {
						mark("content_after_finish")
					}
					if hasText && !sawText {
						sawText = true
						onFirstText()
					}
					if len(c.Delta.ToolCalls) > 0 {
						sawTools = true
					}
					if c.FinishReason != nil && *c.FinishReason != "" {
						finish = *c.FinishReason
					}
				}
			}
			data.Reset()
			hasData = false
			eventType = ""
			continue
		}
		if strings.HasPrefix(line, ":") {
			continue
		}
		field, value, found := strings.Cut(line, ":")
		if !found {
			value = ""
		}
		value = strings.TrimPrefix(value, " ") // SSE 仅移除冒号后的一个空格。
		switch field {
		case "data":
			if data.Len()+len(value)+1 > maxEventBytes {
				return streamResult{Outcome: "event_too_large"}
			}
			data.WriteString(value)
			data.WriteByte('\n')
			hasData = true
		case "event":
			eventType = value
		}
	}
	if sc.Err() != nil {
		return streamResult{Outcome: "read_error"}
	}
	return conclude(false)
}

func judgeJSON(r io.Reader) streamResult {
	b, err := io.ReadAll(io.LimitReader(r, maxEventBytes+1))
	if err != nil {
		return streamResult{Outcome: "read_error"}
	}
	if len(b) > maxEventBytes {
		return streamResult{Outcome: "body_too_large"}
	}
	var v struct {
		Choices []struct {
			Message struct {
				Content   *string           `json:"content"`
				ToolCalls []json.RawMessage `json:"tool_calls"`
			} `json:"message"`
			FinishReason string `json:"finish_reason"`
		} `json:"choices"`
		Error json.RawMessage `json:"error"`
	}
	if !bytes.HasPrefix(bytes.TrimSpace(b), []byte("{")) || json.Unmarshal(b, &v) != nil {
		return streamResult{Outcome: "bad_json"}
	}
	if len(v.Error) > 0 && string(v.Error) != "null" {
		return streamResult{Outcome: "response_error"}
	}
	if len(v.Choices) != 1 {
		return streamResult{Outcome: "unsupported_choices"}
	}
	out := streamResult{ProtocolComplete: true}
	c := v.Choices[0]
	switch {
	case c.FinishReason == "":
		out.Outcome = "missing_finish_reason"
	case c.FinishReason != "stop":
		out.Outcome = "finish_" + c.FinishReason
	case len(c.Message.ToolCalls) > 0:
		out.Outcome = "unsupported_tool_output"
	case c.Message.Content == nil || *c.Message.Content == "":
		out.Outcome = "no_text"
	default:
		out.DeliveryComplete = true
		out.Outcome = "complete"
	}
	return out
}
