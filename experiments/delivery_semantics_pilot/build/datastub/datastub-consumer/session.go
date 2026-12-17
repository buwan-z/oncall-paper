package main

import (
	"context"
	"github.com/gorilla/websocket"
	"sync"
	"time"
)

func startWSSession(conn *websocket.Conn) (context.Context, func()) {
	ctx, cancel := context.WithCancel(serviceContext)
	var once sync.Once
	stop := func() { once.Do(func() { cancel(); conn.Close() }) }
	go func() {
		defer stop()
		conn.SetPongHandler(func(string) error { return conn.SetReadDeadline(time.Now().Add(60 * time.Second)) })
		for {
			conn.SetReadDeadline(time.Now().Add(60 * time.Second))
			if _, _, err := conn.ReadMessage(); err != nil {
				return
			}
		}
	}()
	go func() {
		ticker := time.NewTicker(20 * time.Second)
		defer ticker.Stop()
		defer stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				if err := conn.WriteControl(websocket.PingMessage, nil, time.Now().Add(5*time.Second)); err != nil {
					return
				}
			}
		}
	}()
	return ctx, stop
}

func failWS(conn *websocket.Conn, err error, code int) {
	writeErrorMsg(conn, err)
	conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(code, "subscription initialization failed"), time.Now().Add(time.Second))
}
