package main

import (
	"encoding/json"
	"io"
	"reflect"
	"strings"
)

// Check a complete call sequence against the source before forwarding its
// success tail. Interleaved deltas are correlated by their protocol index.
type toolPart struct {
	id, name, itemID string
	args             strings.Builder
	argsDone, done   bool
}
type toolTrace struct {
	parts     map[int]*toolPart
	order     []int
	size      int
	requireID bool
}

func (t *toolTrace) add(index int, id, name string, value any) error {
	if index < 0 || index > 1<<20 {
		return loss
	}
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
	if p.done || p.argsDone {
		return loss
	}
	if id != "" {
		if p.id != "" && p.id != id {
			return loss
		}
		if p.id == "" {
			for i, part := range t.parts {
				if i != index && part.id == id {
					return loss
				}
			}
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
	} else if value != nil && value != chunk {
		return loss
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
		if float64(int(i)) != i {
			return -1
		}
		return int(i)
	}
	if i, ok := o[key].(int); ok {
		return i
	}
	if _, exists := o[key]; exists {
		return -1
	}
	return fallback
}

func arguments(raw string) object {
	var decoded object
	d := json.NewDecoder(strings.NewReader(raw))
	d.UseNumber()
	if d.Decode(&decoded) != nil || d.Decode(new(any)) != io.EOF {
		return nil
	}
	return decoded
}

func (p *toolPart) matches(item object) bool {
	return p != nil && item["id"] == p.itemID && item["call_id"] == p.id &&
		item["name"] == p.name && p.sameArgs(str(item["arguments"]))
}

func (p *toolPart) sameArgs(raw string) bool {
	a := arguments(p.args.String())
	return a != nil && reflect.DeepEqual(a, arguments(raw))
}

// Responses repeats the call in argument, item and response completion
// events. A consistent delta stream alone cannot establish the final call.
func (t *toolTrace) responseStream(m object) error {
	n := index(m, "output_index", -1)
	p := t.parts[n]
	item := asMap(m["item"])
	switch m["type"] {
	case "response.output_item.added":
		if item["type"] == "function_call" {
			if p != nil || str(item["id"]) == "" || str(item["call_id"]) == "" ||
				t.add(n, str(item["call_id"]), str(item["name"]), item["arguments"]) != nil {
				return loss
			}
			t.parts[n].itemID = str(item["id"])
		}
	case "response.function_call_arguments.delta":
		if p == nil || m["item_id"] != p.itemID {
			return loss
		}
		return t.add(n, "", "", m["delta"])
	case "response.function_call_arguments.done":
		if p == nil || p.argsDone || m["item_id"] != p.itemID ||
			m["name"] != nil && m["name"] != p.name || !p.sameArgs(str(m["arguments"])) {
			return loss
		}
		p.argsDone = true
	case "response.output_item.done":
		if item["type"] == "function_call" || p != nil {
			if p == nil || p.done || !p.argsDone || !p.matches(item) {
				return loss
			}
			p.done = true
		}
	case "response.completed":
		count := 0
		for i, raw := range array(asMap(m["response"])["output"]) {
			final := asMap(raw)
			if final["type"] == "function_call" {
				part := t.parts[i]
				if part == nil || !part.done || !part.matches(final) {
					return loss
				}
				count++
			}
		}
		if count != len(t.order) {
			return loss
		}
	}
	return nil
}

func (t *toolTrace) read(fmt string, stream bool, m object) error {
	t.requireID = fmt != "gemini"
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
			if stream {
				n = -1
			}
			if err := t.add(index(call, "index", n), str(call["id"]), str(fn["name"]), fn["arguments"]); err != nil {
				return err
			}
		}
	case "messages":
		if stream {
			n := index(m, "index", -1)
			p := t.parts[n]
			block := asMap(m["content_block"])
			if block["type"] == "tool_use" {
				if p != nil || str(block["id"]) == "" {
					return loss
				}
				var input any
				if len(asMap(block["input"])) > 0 {
					input = block["input"]
				}
				return t.add(n, str(block["id"]), str(block["name"]), input)
			}
			if d := asMap(m["delta"]); d["type"] == "input_json_delta" {
				if p == nil {
					return loss
				}
				return t.add(n, "", "", d["partial_json"])
			}
			if m["type"] == "content_block_stop" && p != nil {
				if p.done {
					return loss
				}
				p.done = true
			}
			if m["type"] == "message_stop" {
				for _, part := range t.parts {
					if !part.done {
						return loss
					}
				}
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
			return t.responseStream(m)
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
		if a.name == "" || a.name != b.name || (a.id != "" && a.id != b.id) ||
			t.requireID && a.id == "" || out.requireID && b.id == "" {
			return false
		}
		if !a.sameArgs(b.args.String()) {
			return false
		}
	}
	return true
}
