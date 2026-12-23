package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/QuantumNous/new-api/relaykit/relayconvert/kitutil"
	prices "github.com/pydantic/genai-prices/packages/go"
)

func id() string {
	var b [16]byte
	rand.Read(b[:])
	return "resp_" + hex.EncodeToString(b[:])
}

var client = &http.Client{
	Transport:     &http.Transport{DialContext: (&net.Dialer{Timeout: 10 * time.Second}).DialContext, DisableCompression: true, TLSHandshakeTimeout: 10 * time.Second, ResponseHeaderTimeout: 60 * time.Second, MaxIdleConns: 10, MaxIdleConnsPerHost: 7, IdleConnTimeout: 30 * time.Second},
	Timeout:       3 * time.Minute,
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

func handle(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if recover() != nil {
			panic(http.ErrAbortHandler)
		}
	}()
	if r.Method == "GET" && r.URL.Path == "/ready" {
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if r.Method != "POST" || (r.URL.Path != "/infer" && r.URL.Path != "/lookup") {
		http.NotFound(w, r)
		return
	}
	var j job
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxBody+16384))
	d.DisallowUnknownFields()
	if r.URL.Path == "/lookup" {
		var q lookup
		if d.Decode(&q) != nil || d.Decode(new(any)) != io.EOF {
			w.WriteHeader(400)
			return
		}
		json.NewEncoder(w).Encode(q.report(r.Context()))
		return
	}
	if d.Decode(&j) != nil || d.Decode(new(any)) != io.EOF {
		w.WriteHeader(400)
		return
	}
	w.Header().Set("Content-Type", "application/x-ndjson")
	enc := json.NewEncoder(w)
	result := relay(r.Context(), j, func(o object) error {
		if err := enc.Encode(object{"event": o}); err != nil {
			return err
		}
		return http.NewResponseController(w).Flush()
	})
	if j.Stream && j.Source == "chat" && result["status"] == 200 {
		enc.Encode(object{"event": "[DONE]"})
	}
	enc.Encode(object{"result": result})
}

func main() {
	discard := func(string) {}
	kitutil.SetLogging(discard, discard)
	kitutil.SetSystemErrorLogging(discard)
	if len(os.Args) < 2 || len(os.Args) > 3 {
		os.Exit(2)
	}
	if len(os.Args) == 3 {
		raw, err := os.ReadFile(os.Args[2])
		if err != nil || len(raw) > 4<<20 {
			os.Exit(3)
		}
		calculator, err = prices.NewCalculatorFromJSON(raw)
		if err != nil {
			os.Exit(3)
		}
		h := sha256.Sum256(raw)
		priceVersion = hex.EncodeToString(h[:])
	}
	if os.Args[1] == "--check" {
		return
	}
	syscall.Umask(0077)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
	defer stop()
	l, err := net.Listen("unix", os.Args[1])
	if err != nil {
		os.Exit(4)
	}
	defer l.Close()
	server := &http.Server{Handler: http.HandlerFunc(handle), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 190 * time.Second, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 4096, ErrorLog: log.New(io.Discard, "", 0)}
	go func() { <-ctx.Done(); server.Close() }()
	if err = server.Serve(l); !errors.Is(err, http.ErrServerClosed) {
		os.Exit(5)
	}
}
