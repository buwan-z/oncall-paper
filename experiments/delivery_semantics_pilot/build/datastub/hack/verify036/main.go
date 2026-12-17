// verify036 runs real producer/consumer images on a disposable Docker network.
// It does not use Kubernetes or modify host network settings.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	pb "github.com/fudan-se/kubeedge/datastub/datastub-producer/v1beta1"
	"github.com/gorilla/websocket"
	"google.golang.org/grpc"
)

func docker(args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	b, e := exec.CommandContext(ctx, "docker", args...).CombinedOutput()
	return strings.TrimSpace(string(b)), e
}
func must(args ...string) string {
	out, err := docker(args...)
	if err != nil {
		panic(fmt.Sprintf("docker %v: %v %s", args, err, out))
	}
	return out
}

type observation struct {
	mu           sync.Mutex
	Messages     int            `json:"messages"`
	MaxGap       float64        `json:"max_message_gap_seconds"`
	Errors       []string       `json:"errors"`
	Topics       map[string]int `json:"topic_latest_sequences"`
	updates      map[string]time.Time
	MaxUpdateGap float64 `json:"max_device_update_gap_seconds"`
	last         time.Time
}

func (o *observation) addError(err error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.Errors = append(o.Errors, err.Error())
}

type item struct {
	Name   string                 `json:"device_name"`
	Status string                 `json:"device_status"`
	Mode   string                 `json:"data_mode"`
	Msg    map[string]interface{} `json:"device_msg"`
	Raw    json.RawMessage        `json:"device_raw"`
}

func main() {
	duration := flag.Duration("duration", 10*time.Minute, "load duration, maximum 10 minutes")
	output := flag.String("output", "/tmp/datastub036-load", "results directory")
	flag.Parse()
	if *duration > 10*time.Minute || *duration < 10*time.Second {
		panic("duration must be between 10s and 10m")
	}
	if err := os.MkdirAll(*output, 0755); err != nil {
		panic(err)
	}
	root, err := os.MkdirTemp("/tmp", "datastub036-fixture-")
	if err != nil {
		panic(err)
	}
	defer os.RemoveAll(root)
	suffix := strconv.FormatInt(time.Now().UnixNano(), 36)
	network, pname, cname := "ds036-"+suffix, "ds036-p-"+suffix, "ds036-c-"+suffix
	must("network", "create", network)
	defer docker("network", "rm", network)
	var networks []struct {
		IPAM struct{ Config []struct{ Gateway string } }
	}
	if err := json.Unmarshal([]byte(must("network", "inspect", network)), &networks); err != nil {
		panic(err)
	}
	gateway := networks[0].IPAM.Config[0].Gateway
	var outage atomic.Bool
	var trimFields atomic.Bool
	var requests, newTCP, failed atomic.Int64
	var registrations sync.Map
	sub := func(device, topic, app string) map[string]interface{} {
		mode := "filtered"
		fields := []string{"*"}
		if app == "load-raw" {
			mode = "raw"
			fields = nil
		}
		if app == "load-combined" {
			mode = "filtered+raw"
		}
		if trimFields.Load() && device == "d0" && app == "load" {
			fields = []string{"sequence"}
		}
		return map[string]interface{}{"app_id": app, "device_name": device, "device_topic": topic, "data_mode": mode, "device_fields": fields}
	}
	listener, e := net.Listen("tcp", "0.0.0.0:0")
	if e != nil {
		panic(e)
	}
	registryURL := fmt.Sprintf("http://%s:%d", gateway, listener.Addr().(*net.TCPAddr).Port)
	server := &http.Server{ReadHeaderTimeout: time.Second, ConnState: func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			newTCP.Add(1)
		}
	}}
	server.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if outage.Load() {
			failed.Add(1)
			http.Error(w, "controlled outage", 503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/register_producer_address":
			var p map[string]interface{}
			if json.NewDecoder(r.Body).Decode(&p) != nil {
				http.Error(w, "bad body", 400)
				return
			}
			registrations.Store(fmt.Sprint(p["device_name"])+"/"+fmt.Sprint(p["device_topic"]), p)
			json.NewEncoder(w).Encode(map[string]bool{"success": true})
		case "/get_producer_address":
			p, ok := registrations.Load(r.URL.Query().Get("device_name") + "/" + r.URL.Query().Get("device_topic"))
			if !ok {
				http.Error(w, "not registered", 404)
				return
			}
			json.NewEncoder(w).Encode(p)
		case "/get_consumer_subscriptions":
			var subs []map[string]interface{}
			if app := r.URL.Query().Get("app_id"); app != "" {
				for i := 0; i < 20; i++ {
					subs = append(subs, sub(fmt.Sprintf("d%d", i), fmt.Sprintf("event_t%d", i), app))
				}
			} else {
				for _, app := range []string{"load", "load-raw", "load-combined"} {
					subs = append(subs, sub(r.URL.Query().Get("device_name"), r.URL.Query().Get("device_topic"), app))
				}
			}
			json.NewEncoder(w).Encode(subs)
		default:
			http.NotFound(w, r)
		}
	})
	go server.Serve(listener)
	defer server.Close()
	configP := fmt.Sprintf("cloud_registry_url: %s\nkeepalive_interval: 1m\npublisher_port: 20000\n", registryURL)
	configC := fmt.Sprintf("cloud_registry_url: %s\naddress: 0.0.0.0\nport: 9511\n", registryURL)
	os.WriteFile(filepath.Join(root, "producer.yaml"), []byte(configP), 0644)
	os.WriteFile(filepath.Join(root, "consumer.yaml"), []byte(configC), 0644)
	os.Mkdir(filepath.Join(root, "socket"), 0777)
	image := "privreg.com:8443/huajuan6848/fdke-datastub-"
	defer docker("rm", "-f", pname)
	must("run", "-d", "--name", pname, "--network", network, "--entrypoint", "sh", "-v", filepath.Join(root, "producer.yaml")+":/app/config.yaml:ro", "-v", filepath.Join(root, "socket")+":/etc/kubeedge", image+"producer:0.3.6", "-c", "export NODE_IP=$(hostname -i); exec /app/datastub-producer")
	defer docker("rm", "-f", pname)
	defer docker("rm", "-f", cname)
	must("run", "-d", "--name", cname, "--network", network, "-p", "127.0.0.1::9511", "-v", filepath.Join(root, "consumer.yaml")+":/app/config.yaml:ro", image+"consumer:0.3.6")
	defer docker("rm", "-f", cname)
	defer func() {
		for name, component := range map[string]string{pname: "producer", cname: "consumer"} {
			logs, _ := docker("logs", name)
			os.WriteFile(filepath.Join(*output, component+".log"), []byte(logs), 0644)
		}
	}()
	socket := filepath.Join(root, "socket", "datastub", "ds.sock")
	deadline := time.Now().Add(20 * time.Second)
	for {
		if _, err := os.Stat(socket); err == nil {
			break
		}
		if time.Now().After(deadline) {
			panic("producer socket did not start")
		}
		time.Sleep(100 * time.Millisecond)
	}
	connection, err := grpc.Dial("passthrough:///fixture", grpc.WithInsecure(), grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}))
	if err != nil {
		panic(err)
	}
	defer connection.Close()
	client := pb.NewDataStubServiceClient(connection)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var pushes, pushFailures atomic.Int64
	var maxPushUS atomic.Int64
	for i := 0; i < 20; i++ {
		i := i
		go func() {
			ticker := time.NewTicker(100 * time.Millisecond)
			defer ticker.Stop()
			sequence := 0
			for {
				select {
				case <-ctx.Done():
					return
				case <-ticker.C:
					sequence++
					payload, _ := json.Marshal(map[string]interface{}{"parsed": map[string]interface{}{"device_msg": map[string]interface{}{"sequence": sequence, "value": i}, "device_time": time.Now().UTC().Format("2006-01-02 15:04:05.000")}, "raw": map[string]int{"sequence": sequence, "device": i}})
					call, cancel := context.WithTimeout(ctx, time.Second)
					started := time.Now()
					_, err := client.PushDeviceEvent(call, &pb.PushDeviceEventRequest{Device: &pb.Device{Name: fmt.Sprintf("d%d", i)}, Event: &pb.DeviceEvent{Name: fmt.Sprintf("t%d", i), Payload: payload}})
					cancel()
					elapsed := time.Since(started).Microseconds()
					for old := maxPushUS.Load(); elapsed > old; old = maxPushUS.Load() {
						if maxPushUS.CompareAndSwap(old, elapsed) {
							break
						}
					}
					pushes.Add(1)
					if err != nil && ctx.Err() == nil {
						pushFailures.Add(1)
					}
				}
			}
		}()
	}
	deadline = time.Now().Add(10 * time.Second)
	for {
		count := 0
		registrations.Range(func(_, _ interface{}) bool { count++; return true })
		if count == 20 {
			break
		}
		if time.Now().After(deadline) {
			panic("sources did not register")
		}
		time.Sleep(50 * time.Millisecond)
	}
	wsURL := "ws://" + must("port", cname, "9511/tcp") + "/subscribe?app_id="
	var adoptionNS, trimStartNS atomic.Int64
	observations := map[string]*observation{}
	for _, app := range []string{"load", "load-raw", "load-combined"} {
		conn, _, err := websocket.DefaultDialer.Dial(wsURL+app, nil)
		if err != nil {
			panic(err)
		}
		defer conn.Close()
		o := &observation{Topics: make(map[string]int), updates: make(map[string]time.Time)}
		observations[app] = o
		go func(app string, conn *websocket.Conn, o *observation) {
			for {
				var message struct {
					Data  []item `json:"data"`
					Error string `json:"error"`
				}
				if err := conn.ReadJSON(&message); err != nil {
					if ctx.Err() == nil {
						o.addError(err)
					}
					return
				}
				if message.Error != "" {
					o.addError(fmt.Errorf("%s", message.Error))
					continue
				}
				now := time.Now()
				o.mu.Lock()
				if !o.last.IsZero() {
					gap := now.Sub(o.last).Seconds()
					o.MaxGap = max(o.MaxGap, gap)
				}
				o.last = now
				o.Messages++
				o.mu.Unlock()
				for _, v := range message.Data {
					if v.Status != "ok" {
						continue
					}
					sequence, _ := v.Msg["sequence"].(float64)
					if app == "load-raw" {
						var raw struct {
							Sequence int `json:"sequence"`
						}
						json.Unmarshal(v.Raw, &raw)
						sequence = float64(raw.Sequence)
					}
					o.mu.Lock()
					if o.Topics[v.Name] != int(sequence) {
						if previous := o.updates[v.Name]; !previous.IsZero() {
							o.MaxUpdateGap = max(o.MaxUpdateGap, now.Sub(previous).Seconds())
						}
						o.Topics[v.Name] = int(sequence)
						o.updates[v.Name] = now
					}
					o.mu.Unlock()
					switch app {
					case "load":
						if v.Msg == nil || len(v.Raw) > 0 {
							o.addError(fmt.Errorf("invalid filtered item"))
						}
						if trimFields.Load() && v.Name == "d0" && v.Msg != nil {
							if _, exists := v.Msg["value"]; !exists {
								adoptionNS.CompareAndSwap(0, now.UnixNano())
							}
						}
					case "load-raw":
						if len(v.Raw) == 0 || v.Msg != nil {
							o.addError(fmt.Errorf("invalid raw item"))
						}
					case "load-combined":
						if v.Msg == nil || len(v.Raw) == 0 {
							o.addError(fmt.Errorf("invalid combined item"))
						}
					}
				}
			}
		}(app, conn, o)
	}
	var reconnects, reconnectFailures atomic.Int64
	reconnect := func(count int) {
		for i := 0; i < count && ctx.Err() == nil; i++ {
			conn, _, err := websocket.DefaultDialer.Dial(wsURL+"load", nil)
			if err == nil {
				conn.SetReadDeadline(time.Now().Add(2 * time.Second))
				var result struct {
					Error string `json:"error"`
				}
				err = conn.ReadJSON(&result)
				if result.Error != "" {
					err = fmt.Errorf("%s", result.Error)
				}
				conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(1000, "test"), time.Now().Add(time.Second))
				conn.Close()
			}
			if err != nil {
				reconnectFailures.Add(1)
			}
			reconnects.Add(1)
		}
	}
	started := time.Now()
	outageStart, outageEnd := 120*time.Second, 150*time.Second
	if *duration < 3*time.Minute {
		outageStart = *duration / 3
		outageEnd = outageStart + min(8*time.Second, *duration/3)
	}
	metrics, _ := os.Create(filepath.Join(*output, "resources.jsonl"))
	defer metrics.Close()
	var outageMessagesBefore, outageMessagesAfter int
	for time.Since(started) < *duration {
		elapsed := time.Since(started)
		if elapsed >= outageStart && !outage.Load() && elapsed < outageEnd {
			outage.Store(true)
			o := observations["load"]
			o.mu.Lock()
			outageMessagesBefore = o.Messages
			o.mu.Unlock()
			go reconnect(10)
		}
		if elapsed >= outageEnd && outage.Load() {
			outage.Store(false)
			o := observations["load"]
			o.mu.Lock()
			outageMessagesAfter = o.Messages
			o.mu.Unlock()
		}
		if elapsed >= time.Second && reconnects.Load() == 0 {
			reconnects.Store(-1)
			go func() { reconnect(300); reconnects.Add(1) }()
		}
		if elapsed >= outageEnd+10*time.Second && !trimFields.Load() {
			trimStartNS.Store(time.Now().UnixNano())
			trimFields.Store(true)
		}
		row := map[string]interface{}{"elapsed_seconds": elapsed.Seconds(), "pushes": pushes.Load(), "registry_requests": requests.Load()}
		for name, component := range map[string]string{pname: "producer", cname: "consumer"} {
			data, _ := docker("exec", name, "sh", "-c", "echo fd=$(ls /proc/1/fd | wc -l); cat /proc/1/status | grep -E 'Threads|VmRSS'; cat /proc/1/net/tcp /proc/1/net/tcp6")
			row[component] = data
		}
		json.NewEncoder(metrics).Encode(row)
		fmt.Printf("elapsed=%.0fs pushes=%d push_errors=%d registry_requests=%d TCP_created=%d reconnects=%d reconnect_errors=%d outage=%v\n", elapsed.Seconds(), pushes.Load(), pushFailures.Load(), requests.Load(), newTCP.Load(), reconnects.Load(), reconnectFailures.Load(), outage.Load())
		interval := 15 * time.Second
		if *duration < 3*time.Minute {
			interval = time.Second
		}
		select {
		case <-time.After(min(interval, *duration-time.Since(started))):
		case <-ctx.Done():
		}
	}
	cancel()
	for _, o := range observations {
		o.mu.Lock()
		defer o.mu.Unlock()
	}
	summary := map[string]interface{}{"duration_seconds": time.Since(started).Seconds(), "topics": 20, "hz_per_topic": 10, "pushes": pushes.Load(), "push_errors": pushFailures.Load(), "max_push_microseconds": maxPushUS.Load(), "registry_requests": requests.Load(), "registry_new_tcp_connections": newTCP.Load(), "registry_injected_failures": failed.Load(), "reconnections": reconnects.Load(), "reconnection_errors": reconnectFailures.Load(), "outage_seconds": (outageEnd - outageStart).Seconds(), "messages_during_outage": outageMessagesAfter - outageMessagesBefore, "field_change_observed": adoptionNS.Load() != 0, "observations": observations}
	if adoptionNS.Load() != 0 {
		summary["field_change_adoption_seconds"] = float64(adoptionNS.Load()-trimStartNS.Load()) / float64(time.Second)
	}
	passed := pushFailures.Load() == 0 && reconnectFailures.Load() == 0 && outageMessagesAfter > outageMessagesBefore && failed.Load() > 0
	for _, o := range observations {
		passed = passed && o.MaxGap < 1 && o.MaxUpdateGap < 1 && len(o.Topics) == 20 && o.Messages > 10 && len(o.Errors) == 0
	}
	if *duration >= 3*time.Minute {
		passed = passed && reconnects.Load() >= 300 && adoptionNS.Load() != 0 && time.Duration(adoptionNS.Load()-trimStartNS.Load()) <= 10*time.Second
	}
	summary["passed"] = passed
	data, _ := json.MarshalIndent(summary, "", "  ")
	os.WriteFile(filepath.Join(*output, "summary.json"), append(data, '\n'), 0644)
	fmt.Println(string(data))
	if !passed {
		panic("integration acceptance failed; inspect summary.json")
	}
}
