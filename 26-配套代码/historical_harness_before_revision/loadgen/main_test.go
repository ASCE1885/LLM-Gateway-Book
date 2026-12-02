package main

import (
	"strings"
	"testing"
)

// 评审给出的各种响应：格式差异、错误事件、残缺 JSON、空响应、只有 role 的开场分片、
// 工具调用字段缺失 / null / [] / 只有 index（都不算输出）与正常的工具调用增量
func TestJudgeStream(t *testing.T) {
	cases := []struct{ name, body, want string }{
		{"紧凑格式的正常内容流", "data: {\"choices\":[{\"delta\":{\"content\":\"hi\"}}]}\n\ndata: [DONE]\n\n", ""},
		{"冒号后带空格的正常内容流", "data: {\"choices\": [{\"delta\": {\"content\": \"hi\"}}]}\n\ndata: [DONE]\n\n", ""},
		{"正常内容后出现带空格、换了字段顺序的 error",
			"data: {\"choices\":[{\"delta\":{\"content\":\"hi\"}}]}\n\ndata: {\"id\": \"x\", \"error\": {\"message\": \"boom\"}}\n\ndata: [DONE]\n\n", "stream_error"},
		{"含 content 字样的残缺 JSON 后接 [DONE]", "data: {\"choices\":[{\"delta\":{\"content\":\"hi\"\n\ndata: [DONE]\n\n", "bad_json"},
		{"空的 200", "", "no_content"},
		{"只有 role 的开场分片", "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\",\"content\":\"\"}}]}\n\ndata: [DONE]\n\n", "no_content"},
		{"工具调用字段为 null", "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\",\"tool_calls\":null}}]}\n\ndata: [DONE]\n\n", "no_content"},
		{"空的工具调用数组", "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\",\"content\":\"\",\"tool_calls\":[]}}]}\n\ndata: [DONE]\n\n", "no_content"},
		{"只有 index 的工具调用占位", "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":0}]}}]}\n\ndata: [DONE]\n\n", "no_content"},
		{"正常的工具调用增量", "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":0,\"id\":\"call_1\",\"type\":\"function\",\"function\":{\"name\":\"get_weather\",\"arguments\":\"\"}}]}}]}\n\ndata: [DONE]\n\n", ""},
		{"工具调用只有参数片段", "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":0,\"function\":{\"arguments\":\"{\\\"city\\\"\"}}]}}]}\n\ndata: [DONE]\n\n", ""},
		{"有内容但没有 [DONE]", "data: {\"choices\":[{\"delta\":{\"content\":\"hi\"}}]}\n\n", "incomplete"},
	}
	for _, c := range cases {
		got := judgeStream(strings.NewReader(c.body), func() {})
		if got != c.want {
			t.Errorf("%s: 期望 %q，实际 %q", c.name, c.want, got)
		}
	}
}
