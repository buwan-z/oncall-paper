// Captures new isolated observations. The registry is a test HTTP service.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	pb "github.com/fudan-se/kubeedge/datastub/datastub-producer/v1beta1"
	"github.com/gorilla/websocket"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
)

const producerImage = "privreg.com:8443/huajuan6848/fdke-datastub-producer:0.3.6"
const consumerImage = "privreg.com:8443/huajuan6848/fdke-datastub-consumer:0.3.6"

type object = map[string]any

type ledger struct {
	sync.Mutex
	rows []object
}

func (l *ledger) add(row object) {
	l.Lock()
	defer l.Unlock()
	l.rows = append(l.rows, row)
}
func (l *ledger) all() []object {
	l.Lock()
	defer l.Unlock()
	return append([]object{}, l.rows...)
}
func docker(args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, "docker", args...).CombinedOutput()
	return strings.TrimSpace(string(out)), err
}
func must(args ...string) string {
	out, err := docker(args...)
	if err != nil {
		panic(fmt.Errorf("docker %v: %w: %s", args, err, out))
	}
	return out
}
func require(err error) {
	if err != nil {
		panic(err)
	}
}
func eventually(limit time.Duration, ready func() bool) {
	deadline := time.Now().Add(limit)
	for !ready() {
		if time.Now().After(deadline) {
			panic("isolated startup or collection deadline")
		}
		time.Sleep(50 * time.Millisecond)
	}
}
func write(path string, value any) {
	data, err := json.MarshalIndent(value, "", "  ")
	require(err)
	require(os.WriteFile(path, append(data, '\n'), 0644))
}
func get(address string) object {
	client := &http.Client{Timeout: 2 * time.Second}
	response, err := client.Get(address)
	require(err)
	defer response.Body.Close()
	var rows any
	if response.StatusCode == 200 {
		require(json.NewDecoder(response.Body).Decode(&rows))
	}
	return object{"status": response.StatusCode, "rows": rows}
}

func capture(family string, layout int, fault bool, gateway, network string) object {
	tag := fmt.Sprintf("%s-%d", family, layout)
	app, other := "display-"+tag, "auxiliary-"+tag
	device, control := "sensor-"+tag, "peer-"+tag
	topic := "event_tick"
	requestApp := app
	if fault && family == "F02" {
		requestApp = other
	}
	deployed := !(fault && family == "F01")
	effective := deployed && !(fault && family == "F03")
	outage := &atomic.Bool{}
	began := time.Now()
	now := func() int64 { return time.Since(began).Milliseconds() }
	sends, frames, requests := &ledger{}, &ledger{}, &ledger{}
	var addresses sync.Map
	rules := map[string][]string{other: {control}, app: {control}}
	if effective {
		rules[app] = append(rules[app], device)
	}
	rule := func(app, dev string) object {
		return object{"app_id": app, "device_name": dev, "device_topic": topic, "data_mode": "filtered", "device_fields": []string{"sequence", "temperature"}}
	}
	ln, err := net.Listen("tcp", net.JoinHostPort(gateway, "0"))
	require(err)
	registry := "http://" + ln.Addr().String()
	server := &http.Server{ReadHeaderTimeout: time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		query := r.URL.Query()
		row := object{"t": now(), "path": r.URL.Path, "query": query}
		status := 200
		defer func() { row["status"] = status; requests.add(row) }()
		if outage.Load() {
			status = 503
			http.Error(w, "temporarily unavailable", status)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/register_producer_address":
			var body object
			if json.NewDecoder(r.Body).Decode(&body) != nil {
				status = 400
				http.Error(w, "invalid input", status)
				return
			}
			addresses.Store(fmt.Sprint(body["device_name"])+"/"+fmt.Sprint(body["device_topic"]), body)
			json.NewEncoder(w).Encode(object{"success": true})
		case "/get_producer_address":
			value, ok := addresses.Load(query.Get("device_name") + "/" + query.Get("device_topic"))
			if !ok {
				status = 404
				http.NotFound(w, r)
				return
			}
			json.NewEncoder(w).Encode(value)
		case "/get_consumer_subscriptions":
			rows := []object{}
			for _, candidate := range []string{app, other} {
				for _, dev := range rules[candidate] {
					if query.Get("app_id") == candidate || (query.Get("app_id") == "" && query.Get("device_name") == dev) {
						rows = append(rows, rule(candidate, dev))
					}
				}
			}
			row["rows"] = rows
			json.NewEncoder(w).Encode(rows)
		default:
			status = 404
			http.NotFound(w, r)
		}
	})}
	go func() {
		if err := server.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			panic(err)
		}
	}()
	defer server.Close()
	dir, err := os.MkdirTemp("/tmp", "e5c-")
	require(err)
	defer os.RemoveAll(dir)
	socketDir := filepath.Join(dir, "sock")
	require(os.Mkdir(socketDir, 0755))
	require(os.WriteFile(filepath.Join(dir, "p.yaml"), []byte(fmt.Sprintf("cloud_registry_url: %s\nkeepalive_interval: 1m\npublisher_port: 20000\n", registry)), 0644))
	require(os.WriteFile(filepath.Join(dir, "c.yaml"), []byte(fmt.Sprintf("cloud_registry_url: %s\naddress: 0.0.0.0\nport: 9511\n", registry)), 0644))
	declaredRules := []object{rule(app, control)}
	if deployed {
		declaredRules = append(declaredRules, rule(app, device))
	}
	configPath := filepath.Join(dir, "declared.json")
	write(configPath, declaredRules)

	p, c := network+"-p", network+"-c"
	common := []string{"--pull=never", "-d", "--cpus", "0.5", "--memory", "256m", "--pids-limit", "128", "--network", network, "--label", "purpose=e5-isolated-capture"}
	run := func(name string, args ...string) {
		command := append([]string{"run", "--name", name}, common...)
		must(append(command, args...)...)
	}
	defer docker("rm", "-f", p)
	run(p, "--entrypoint", "sh", "-v", filepath.Join(dir, "p.yaml")+":/app/config.yaml:ro", "-v", socketDir+":/etc/kubeedge", producerImage, "-c", "export NODE_IP=$(hostname -i); exec /app/datastub-producer")
	defer docker("rm", "-f", c)
	run(c, "-p", "127.0.0.1::9511", "-v", filepath.Join(dir, "c.yaml")+":/app/config.yaml:ro", consumerImage)

	socket := filepath.Join(socketDir, "datastub", "ds.sock")
	eventually(6*time.Second, func() bool { _, err := os.Stat(socket); return err == nil })
	conn, err := grpc.NewClient("passthrough:///local", grpc.WithTransportCredentials(insecure.NewCredentials()), grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}))
	require(err)
	defer conn.Close()
	stub := pb.NewDataStubServiceClient(conn)
	seq := 0
	push := func(dev string) bool {
		seq++
		payload, err := json.Marshal(object{"parsed": object{"device_msg": object{"sequence": seq, "temperature": 20 + seq}, "device_time": "2026-12-17 00:00:00.000"}, "raw": object{"sequence": seq}})
		require(err)
		ctx, cancel := context.WithTimeout(context.Background(), 550*time.Millisecond)
		defer cancel()
		t := now()
		_, err = stub.PushDeviceEvent(ctx, &pb.PushDeviceEventRequest{Device: &pb.Device{Name: dev}, Event: &pb.DeviceEvent{Name: "tick", Payload: payload}})
		row := object{"t": t, "device": dev, "topic": topic, "sequence": seq, "ok": err == nil}
		if err != nil {
			row["error"] = err.Error()
		}
		sends.add(row)
		return err == nil
	}
	eventually(4*time.Second, func() bool { return push(device) && push(control) })
	eventually(3*time.Second, func() bool {
		_, a := addresses.Load(device + "/" + topic)
		_, b := addresses.Load(control + "/" + topic)
		return a && b
	})
	if fault && family == "F13" {
		must("stop", "--time", "1", p)
	}
	if fault && family == "F09" {
		outage.Store(true)
	}

	actualRules := get(registry + "/get_consumer_subscriptions?app_id=" + url.QueryEscape(app))
	addressResult := get(registry + "/get_producer_address?device_name=" + url.QueryEscape(device) + "&device_topic=" + topic)
	producerState := must("inspect", "--format", "{{json .State}}", p)
	var state object
	require(json.Unmarshal([]byte(producerState), &state))
	actor := must("port", c, "9511/tcp")
    expectedRoute := "/subscribe"
    route := expectedRoute
    if fault && family == "F11" {
        route = "/unconfigured-subscription-route"
    }
    baseURL := "ws://" + actor
    query := "?app_id=" + url.QueryEscape(requestApp)
    dial := func(target string) (*websocket.Conn, int, error) {
        dialer := websocket.Dialer{HandshakeTimeout: 450 * time.Millisecond}
        socket, response, err := dialer.Dial(baseURL + target + query, nil)
        if response != nil && err != nil { return socket, response.StatusCode, err }
        return socket, 0, err
    }
    // Wait for the real route to serve before applying a negative intervention.
    var verified *websocket.Conn
    eventually(5*time.Second, func() bool {
        var err error
        verified, _, err = dial(expectedRoute)
        return err == nil
    })
    verified.Close()
    if fault && family == "F16" {
        must("stop", "--time", "1", c)
    }
    ws, httpStatus, dialError := dial(route)
    wsOpen := dialError == nil
    if fault && (family == "F11" || family == "F16") && wsOpen {
        panic("negative test unexpectedly opened a WebSocket")
    }
    if (!fault || family == "F12") && !wsOpen {
        panic("control WebSocket failed")
    }
    var reader sync.WaitGroup
    if wsOpen {
        reader.Add(1)
        go func() {
            defer reader.Done()
            for {
                var frame object
                if err := ws.ReadJSON(&frame); err != nil {
                    frames.add(object{"t": now(), "read_end": err.Error()})
                    return
                }
                frames.add(object{"t": now(), "frame": frame})
            }
        }()
    }
	time.Sleep(350 * time.Millisecond)
	windowStart := now()
	noTrigger := !fault && family == "F05"
	for i := 0; i < 12; i++ {
		if !(family == "F05") {
			push(device)
		}
		if !(fault && family == "F13") {
			push(control)
		}
		time.Sleep(75 * time.Millisecond)
	}
	time.Sleep(250 * time.Millisecond)
	windowEnd := now() + 1
	if wsOpen { ws.Close() }; reader.Wait()
	rawDeclared, err := os.ReadFile(configPath)
	require(err)
	consumerLog, _ := docker("logs", c)
	producerLog, _ := docker("logs", p)
    consumerState := must("inspect", "--format", "{{.State.Running}}", c)
    var application object
    if family == "F12" {
        required := "temperature"
        if fault { required = "temperatureC" }
        for _, entry := range frames.all() {
            if entry["t"].(int64) < windowStart { continue }
            frame, ok := entry["frame"].(object)
            if !ok { continue }
            items, ok := frame["data"].([]interface{})
            if !ok { continue }
            for _, raw := range items {
                item, ok := raw.(map[string]interface{})
                if !ok || item["device_name"] != device || item["device_topic"] != topic { continue }
                msg, ok := item["device_msg"].(map[string]interface{})
                if !ok || msg["sequence"] == nil { continue }
                _, present := msg[required]
                application = object{"sample": msg["sequence"], "required_field": required,
                                     "received_fields": msg, "mapping_error": !present, "display_missing": !present}
                break
            }
            if application != nil { break }
        }
        if application == nil { panic("no target sample reached the display adapter") }
    }
    dialDetail := ""
    if dialError != nil { dialDetail = dialError.Error() }
    return object{
        "route": route, "expected_route": expectedRoute, "http_status": httpStatus, "dial_error": dialDetail,
        "expected_route_worked_before_intervention": true, "application": application, "consumer_running": consumerState == "true",
        "app": app, "requested_app": requestApp, "device": device, "topic": topic,
		"window": []int64{windowStart, windowEnd}, "ws_open": wsOpen, "frames": frames.all(),
		"source_attempts": sends.all(), "trigger_expected": !noTrigger, "producer_state": state,
		"deployed_fixture": json.RawMessage(rawDeclared), "runtime_query": actualRules, "address_query": addressResult,
		"registry_requests": requests.all(), "producer_log": producerLog, "consumer_log": consumerLog,
		"images": object{"producer": must("image", "inspect", "--format", "{{.Id}}", producerImage), "consumer": must("image", "inspect", "--format", "{{.Id}}", consumerImage)},
	}
}

func main() {
	family := flag.String("family", "", "capture case family")
	layout := flag.Int("layout", 0, "deployment layout")
	output := flag.String("output", "", "new JSON path")
	flag.Parse()
	switch *family {
	case "F11", "F12", "F16":
	default:
		panic("unsupported capture family")
	}
	if *layout < 0 || *layout > 2 || *output == "" {
		panic("layout 0..2 and output are required")
	}
	if _, err := os.Stat(*output); !os.IsNotExist(err) {
		panic("refusing to replace a capture")
	}
	network := fmt.Sprintf("e5-%s-%d-%d", strings.ToLower(*family), *layout, time.Now().UnixNano())
	must("network", "create", "--label", "purpose=e5-isolated-capture", network)
	defer docker("network", "rm", network)
	gateway := must("network", "inspect", network, "--format", "{{(index .IPAM.Config 0).Gateway}}")
	fault := capture(*family, *layout, true, gateway, network)
	control := capture(*family, *layout, false, gateway, network)
	write(*output, object{"family": *family, "layout": *layout, "recorded_utc": time.Now().UTC(),
		"boundary": "direct gRPC, real Producer and Consumer, simulated registry and declared configuration store, Docker status",
		"fault":    fault, "control": control})
}
