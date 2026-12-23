package main

import (
	"encoding/json"
	"reflect"
	"strings"
)

// Check a complete call sequence against the source before forwarding its
// success tail. Interleaved deltas are correlated by their protocol index.
type toolPart struct {
	id, name string
	args     strings.Builder
}
type toolTrace struct {
	parts map[int]*toolPart
	order []int
	size  int
}

func (t *toolTrace) add(index int, id, name string, value any) error {
	if t.parts == nil {
		t.parts = make(map[int]*toolPart)
	}
	p := t.parts[index]
	if p == nil {
		if len(t.parts) >= 128 {
			return loss
		}
		p = &toolPart{}
		t.parts[index] = p
		t.order = append(t.order, index)
	}
	if id != "" {
		if p.id != "" && p.id != id {
			return loss
		}
		p.id = id
	}
	if name != "" {
		if p.name != "" && p.name != name {
			return loss
		}
		p.name = name
	}
	chunk := str(value)
	if obj := asMap(value); obj != nil {
		raw, err := json.Marshal(obj)
		if err != nil {
			return loss
		}
		chunk = string(raw)
	}
	t.size += len(chunk)
	if t.size > maxBody {
		return loss
	}
	p.args.WriteString(chunk)
	return nil
}
func index(o object, key string, fallback int) int {
	if i, ok := o[key].(float64); ok {
		return int(i)
	}
	if i, ok := o[key].(int); ok {
		return i
	}
	return fallback
}

func (t *toolTrace) read(fmt string, stream bool, m object) error {
	switch fmt {
	case "chat":
		c := first(m["choices"])
		row := asMap(c["message"])
		if stream {
			row = asMap(c["delta"])
		}
		for n, raw := range array(row["tool_calls"]) {
			call := asMap(raw)
			fn := asMap(call["function"])
			if err := t.add(index(call, "index", n), str(call["id"]), str(fn["name"]), fn["arguments"]); err != nil {
				return err
			}
		}
	case "messages":
		if stream {
			n := index(m, "index", 0)
			block := asMap(m["content_block"])
			if block["type"] == "tool_use" {
				var input any
				if len(asMap(block["input"])) > 0 {
					input = block["input"]
				}
				return t.add(n, str(block["id"]), str(block["name"]), input)
			}
			if d := asMap(m["delta"]); d["type"] == "input_json_delta" {
				return t.add(n, "", "", d["partial_json"])
			}
		} else {
			for i, v := range array(m["content"]) {
				part := asMap(v)
				if part["type"] == "tool_use" {
					if err := t.add(i, str(part["id"]), str(part["name"]), part["input"]); err != nil {
						return err
					}
				}
			}
		}
	case "responses":
		if stream {
			n := index(m, "output_index", 0)
			if m["type"] == "response.function_call_arguments.delta" {
				return t.add(n, "", "", m["delta"])
			}
			if m["type"] == "response.output_item.added" {
				part := asMap(m["item"])
				if part["type"] == "function_call" {
					return t.add(n, str(part["call_id"]), str(part["name"]), part["arguments"])
				}
			}
		} else {
			for i, v := range array(m["output"]) {
				part := asMap(v)
				if part["type"] == "function_call" {
					if err := t.add(i, str(part["call_id"]), str(part["name"]), part["arguments"]); err != nil {
						return err
					}
				}
			}
		}
	case "gemini":
		for _, part := range array(asMap(first(m["candidates"])["content"])["parts"]) {
			if f := asMap(asMap(part)["functionCall"]); f != nil {
				if err := t.add(len(t.order), str(f["id"]), str(f["name"]), f["args"]); err != nil {
					return err
				}
			}
		}
	}
	return nil
}
func (t *toolTrace) equivalent(out *toolTrace) bool {
	if len(t.order) != len(out.order) {
		return false
	}
	for i, n := range t.order {
		a, b := t.parts[n], out.parts[out.order[i]]
		if a.name == "" || a.name != b.name || (a.id != "" && a.id != b.id) {
			return false
		}
		var inArgs, outArgs object
		if json.Unmarshal([]byte(a.args.String()), &inArgs) != nil || json.Unmarshal([]byte(b.args.String()), &outArgs) != nil || inArgs == nil || !reflect.DeepEqual(inArgs, outArgs) {
			return false
		}
	}
	return true
}
