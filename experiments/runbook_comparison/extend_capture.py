"""Extend the frozen E5 harness in a separate build directory for three live probes."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "end_to_end_e5" / "capture.go"


def replace_once(code, before, after):
    if code.count(before) != 1:
        raise ValueError(f"unexpected upstream capture template for {before!r}")
    return code.replace(before, after)


def main():
    code = BASE.read_text()
    code = replace_once(code, 'case "F01", "F02", "F03", "F05", "F09", "F13":',
                        'case "F11", "F12", "F16":')
    start = code.index('\twsURL :=')
    stop = code.index('\ttime.Sleep(350 * time.Millisecond)', start)
    code = code[:start] + '''\tactor := must("port", c, "9511/tcp")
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
''' + code[stop:]
    code = replace_once(code, '\tws.Close()\n\treader.Wait()', '\tif wsOpen { ws.Close() }; reader.Wait()')
    code = replace_once(code, '\treturn object{\n\t\t"app": app,',
                        '''    consumerState := must("inspect", "--format", "{{.State.Running}}", c)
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
        "app": app,''')
    code = replace_once(code, '"ws_open": true', '"ws_open": wsOpen')
    target = ROOT / "build" / "capture_extended.go"
    target.parent.mkdir(exist_ok=True)
    target.write_text(code)


if __name__ == "__main__":
    main()
