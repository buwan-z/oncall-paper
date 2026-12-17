package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/fudan-se/kubeedge/datastub/consts"
	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"github.com/fudan-se/kubeedge/datastub/types"
	"github.com/gorilla/websocket"
	zmq "github.com/pebbe/zmq4"
	"gopkg.in/yaml.v2"
	"k8s.io/klog/v2"
)

type Config struct {
	RegistryClient   registryclient.Config `yaml:"registry_client"`
	CloudRegistryURL string                `yaml:"cloud_registry_url"`
	Address          string                `yaml:"address"`
	Port             int                   `yaml:"port"`
}

type ErrorMsg struct {
	Error string `json:"error"`
}

type LegacyMsg struct {
	Type       int        `json:"type"`
	Topic      string     `json:"topic"`
	DeviceName string     `json:"device_name"`
	Data       LegacyData `json:"data"`
}

type LegacyData struct {
	Parsed json.RawMessage `json:"parsed"`
	Raw    json.RawMessage `json:"raw"`
}

type SubscribeTarget struct {
	DeviceName string
	Topic      string
	DataMode   string
}

type SnapshotItem struct {
	DeviceType   int             `json:"device_type"`
	DeviceName   string          `json:"device_name"`
	DeviceTopic  string          `json:"device_topic"`
	DeviceStatus string          `json:"device_status"`
	DataMode     string          `json:"data_mode"`
	DeviceMsg    interface{}     `json:"device_msg,omitempty"`
	DeviceRaw    json.RawMessage `json:"device_raw,omitempty"`
	DeviceTime   *types.APITime  `json:"device_time"`
}

type SnapshotMsg struct {
	AppID string         `json:"app_id"`
	Data  []SnapshotItem `json:"data"`
}

type producerFilteredPayload struct {
	DeviceMsg  json.RawMessage `json:"device_msg"`
	DeviceTime string          `json:"device_time"`
}

type producerFilteredRawPayload struct {
	DeviceMsg  json.RawMessage `json:"device_msg"`
	DeviceRaw  json.RawMessage `json:"device_raw"`
	DeviceTime string          `json:"device_time"`
}

type filteredRawSnapshotData struct {
	deviceMsg interface{}
	deviceRaw json.RawMessage
}

const (
	SnapshotStatusOK      = "ok"
	SnapshotStatusMissing = "missing"
	SnapshotStatusError   = "error"
	SnapshotCoalesceDelay = 100 * time.Millisecond
	DefaultDeviceType     = 0
)

var (
	config   Config
	upgrader = websocket.Upgrader{
		CheckOrigin: func(r *http.Request) bool {
			return true
		},
	}
	Version   string
	BuildTime string
)

// 加载配置文件
func loadConfig() (Config, error) {
	file, err := os.Open("config.yaml")
	if err != nil {
		return Config{}, err
	}
	defer file.Close()

	var config Config
	err = yaml.NewDecoder(file).Decode(&config)
	return config, err
}

// 处理订阅请求
func handleSubscribeRequest(w http.ResponseWriter, r *http.Request) {
	query := r.URL.Query()

	// websocket 升级
	wsConn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		http.Error(w, "Failed to upgrade to websocket", http.StatusInternalServerError)
		return
	}

	serveSubscribeWsConn(wsConn, &query)
}

func writeErrorMsg(wsConn *websocket.Conn, err error) error {
	wsConn.SetWriteDeadline(time.Now().Add(5 * time.Second))
	return wsConn.WriteJSON(ErrorMsg{Error: fmt.Sprintf("Failed to subscribe to producer: %v", err)})
}

func serveSubscribeWsConn(wsConn *websocket.Conn, query *url.Values) {
	appID := strings.TrimSpace(query.Get("app_id"))
	if appID != "" {
		serveSnapshotWsConn(wsConn, query, appID)
		return
	}

	if hasLegacySubscribeParams(query) {
		serveLegacyWsConn(wsConn, query)
		return
	}

	defer wsConn.Close()
	failWS(wsConn, fmt.Errorf("app_id is required"), websocket.ClosePolicyViolation)
}

type snapshotEvent struct {
	item SnapshotItem
}

type SnapshotAggregator struct {
	appID    string
	order    []string
	items    map[string]SnapshotItem
	updates  chan snapshotEvent
	done     <-chan struct{}
	write    func(SnapshotMsg) error
	coalesce time.Duration
}

func NewSnapshotAggregator(appID string, targets []SubscribeTarget, coalesce time.Duration, done <-chan struct{}, write func(SnapshotMsg) error) *SnapshotAggregator {
	items := make(map[string]SnapshotItem, len(targets))
	order := make([]string, 0, len(targets))
	for _, target := range targets {
		target.DataMode = effectiveTargetDataMode(target)
		key := targetKey(target.DeviceName, target.Topic)
		if _, ok := items[key]; ok {
			continue
		}
		order = append(order, key)
		items[key] = SnapshotItem{
			DeviceType:   DefaultDeviceType,
			DeviceName:   target.DeviceName,
			DeviceTopic:  target.Topic,
			DeviceStatus: SnapshotStatusMissing,
			DataMode:     target.DataMode,
			DeviceMsg:    nil,
			DeviceTime:   nil,
		}
	}
	return &SnapshotAggregator{
		appID:    appID,
		order:    order,
		items:    items,
		updates:  make(chan snapshotEvent, 128),
		done:     done,
		write:    write,
		coalesce: coalesce,
	}
}

func (a *SnapshotAggregator) Run() {
	var timer *time.Timer
	var timerC <-chan time.Time
	for {
		select {
		case <-a.done:
			if timer != nil {
				timer.Stop()
			}
			return
		case update := <-a.updates:
			key := targetKey(update.item.DeviceName, update.item.DeviceTopic)
			a.items[key] = update.item
			if timer == nil {
				timer = time.NewTimer(a.coalesce)
				timerC = timer.C
			}
		case <-timerC:
			msg := a.snapshot()
			if err := a.write(msg); err != nil {
				klog.Errorf("Failed to write snapshot message: %v", err)
				return
			}
			timer = nil
			timerC = nil
		}
	}
}

func (a *SnapshotAggregator) UpdateData(target SubscribeTarget, data interface{}, deviceTime *time.Time) {
	target.DataMode = effectiveTargetDataMode(target)
	if deviceTime == nil {
		now := time.Now().UTC()
		deviceTime = &now
		klog.Warningf("Missing mapper device_time, using consumer receive time app_id=%s device_name=%s topic=%s",
			a.appID, target.DeviceName, target.Topic)
	}
	apiTime := types.NewAPITime(*deviceTime)
	item := SnapshotItem{
		DeviceType:   DefaultDeviceType,
		DeviceName:   target.DeviceName,
		DeviceTopic:  target.Topic,
		DeviceStatus: SnapshotStatusOK,
		DataMode:     target.DataMode,
		DeviceTime:   &apiTime,
	}
	switch target.DataMode {
	case types.DataModeRaw:
		item.DeviceRaw = normalizeDeviceRaw(data)
	case types.DataModeFilteredRaw:
		combined, ok := data.(filteredRawSnapshotData)
		if !ok {
			item.DeviceStatus = SnapshotStatusError
		} else {
			item.DeviceMsg = combined.deviceMsg
			item.DeviceRaw = combined.deviceRaw
		}
	default:
		item.DeviceMsg = data
	}
	a.send(snapshotEvent{item: item})
}

func (a *SnapshotAggregator) UpdateError(target SubscribeTarget, err error) {
	target.DataMode = effectiveTargetDataMode(target)
	klog.Warningf("Snapshot target error app_id=%s device_name=%s topic=%s: %v", a.appID, target.DeviceName, target.Topic, err)
	a.send(snapshotEvent{
		item: SnapshotItem{
			DeviceType:   DefaultDeviceType,
			DeviceName:   target.DeviceName,
			DeviceTopic:  target.Topic,
			DeviceStatus: SnapshotStatusError,
			DataMode:     target.DataMode,
			DeviceMsg:    nil,
			DeviceTime:   nil,
		},
	})
}

func (a *SnapshotAggregator) send(event snapshotEvent) {
	select {
	case a.updates <- event:
	case <-a.done:
	}
}

func (a *SnapshotAggregator) snapshot() SnapshotMsg {
	data := make([]SnapshotItem, 0, len(a.order))
	for _, key := range a.order {
		data = append(data, a.items[key])
	}
	return SnapshotMsg{
		AppID: a.appID,
		Data:  data,
	}
}

func serveSnapshotWsConn(wsConn *websocket.Conn, query *url.Values, appID string) {
	session, cancel := startWSSession(wsConn)
	defer cancel()
	initCtx, finishInit := context.WithTimeout(session, 2*time.Second)
	defer finishInit()
	for key := range *query {
		if key != "app_id" {
			failWS(wsConn, fmt.Errorf("v1.4 subscribe only supports app_id"), websocket.ClosePolicyViolation)
			return
		}
	}
	r := getRegistry()
	release := r.Subscriptions.Retain(r.SubKey(url.Values{"app_id": {appID}}))
	defer release()
	targets, err := subscriptionTargets(initCtx, appID)
	if err != nil {
		code := websocket.CloseTryAgainLater
		if strings.Contains(err.Error(), "no cached subscriptions") {
			code = websocket.ClosePolicyViolation
		}
		failWS(wsConn, err, code)
		return
	}
	aggregator := NewSnapshotAggregator(appID, targets, SnapshotCoalesceDelay, session.Done(), func(msg SnapshotMsg) error {
		wsConn.SetWriteDeadline(time.Now().Add(5 * time.Second))
		if err := wsConn.WriteJSON(msg); err != nil {
			cancel()
			return err
		}
		return nil
	})
	go aggregator.Run()
	type resolved struct {
		target   SubscribeTarget
		producer *types.ProducerInfo
		err      error
	}
	jobs := make(chan SubscribeTarget)
	results := make(chan resolved, len(targets))
	var wg sync.WaitGroup
	for i := 0; i < min(8, len(targets)); i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for target := range jobs {
				q := url.Values{"device_name": {target.DeviceName}, "device_topic": {target.Topic}}
				p, err := producerForQuery(initCtx, q)
				results <- resolved{target, p, err}
			}
		}()
	}
	go func() {
		defer close(jobs)
		for _, target := range targets {
			select {
			case jobs <- target:
			case <-initCtx.Done():
				return
			}
		}
	}()
	go func() { wg.Wait(); close(results) }()
	started := 0
	for result := range results {
		if session.Err() != nil {
			return
		}
		target := result.target
		if result.err != nil {
			aggregator.UpdateError(target, result.err)
			continue
		}
		q := url.Values{"device_name": {target.DeviceName}, "device_topic": {target.Topic}}
		release := r.Addresses.Retain(r.AddressKey(q))
		defer release()
		prefix := appTopic(target.DeviceName, target.Topic, appID)
		if target.DataMode == types.DataModeRaw {
			prefix = legacyRawTopic(target.DeviceName, target.Topic)
		}
		sub, err := subscribeToProducer(result.producer, prefix)
		if err != nil {
			aggregator.UpdateError(target, err)
			continue
		}
		started++
		go consumeSnapshotTarget(session.Done(), aggregator, target, result.producer, sub)
	}
	if started == 0 {
		select {
		case <-session.Done():
		case <-time.After(SnapshotCoalesceDelay + 50*time.Millisecond):
		}
		wsConn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseTryAgainLater, "producer initialization failed"), time.Now().Add(time.Second))
		return
	}
	<-session.Done()
}

func serveLegacyWsConn(wsConn *websocket.Conn, query *url.Values) {
	session, closeDone := startWSSession(wsConn)
	defer closeDone()
	done := session.Done()
	target, err := parseLegacySubscribeTarget(query)
	if err != nil {
		failWS(wsConn, err, websocket.ClosePolicyViolation)
		return
	}
	initCtx, finishInit := context.WithTimeout(session, 2*time.Second)
	defer finishInit()
	q := url.Values{"device_name": {target.DeviceName}, "device_topic": {target.Topic}}
	r := getRegistry()
	release := r.Addresses.Retain(r.AddressKey(q))
	defer release()
	producer, err := producerForQuery(initCtx, q)
	if err != nil {
		failWS(wsConn, fmt.Errorf("get producer: %w", err), websocket.CloseTryAgainLater)
		return
	}

	sub, err := subscribeToProducer(producer, legacyRawTopic(target.DeviceName, producer.DeviceTopic))
	if err != nil {
		failWS(wsConn, fmt.Errorf("subscribe producer: %w", err), websocket.CloseTryAgainLater)
		closeDone()
		return
	}
	defer sub.Close()

	for {
		select {
		case <-done:
			return
		default:
		}

		frames, err := sub.RecvMessage(0)
		if err != nil {
			if isZmqTimeoutErr(err) {
				continue
			}
			errno := zmq.AsErrno(err)
			if errno == zmq.ETERM || errno == zmq.Errno(syscall.ECONNRESET) {
				return
			}
			writeErrorMsg(wsConn, fmt.Errorf("receive legacy raw: %w", err))
			return
		}
		if len(frames) == 0 {
			continue
		}

		payload := []byte(frames[len(frames)-1])
		msg, err := newLegacyMessage(target, payload)
		if err != nil {
			writeErrorMsg(wsConn, err)
			return
		}
		wsConn.SetWriteDeadline(time.Now().Add(5 * time.Second))
		if err := wsConn.WriteJSON(msg); err != nil {
			closeDone()
			return
		}
	}
}

func newLegacyMessage(target SubscribeTarget, payload []byte) (LegacyMsg, error) {
	var data LegacyData
	if err := json.Unmarshal(payload, &data); err != nil {
		return LegacyMsg{}, fmt.Errorf("legacy raw payload is not valid JSON: %w", err)
	}
	return LegacyMsg{
		Type:       DefaultDeviceType,
		Topic:      target.Topic,
		DeviceName: target.DeviceName,
		Data:       data,
	}, nil
}

func consumeSnapshotTarget(done <-chan struct{}, aggregator *SnapshotAggregator, target SubscribeTarget, producer *types.ProducerInfo, sub *zmq.Socket) {
	defer sub.Close()
	for {
		select {
		case <-done:
			return
		default:
		}

		frames, err := sub.RecvMessage(0)
		if err != nil {
			if isZmqTimeoutErr(err) {
				continue
			}
			errno := zmq.AsErrno(err)
			if errno == zmq.ETERM || errno == zmq.Errno(syscall.ECONNRESET) {
				return
			}
			aggregator.UpdateError(target, fmt.Errorf("receive message: %w", err))
			return
		}
		if len(frames) == 0 {
			continue
		}

		payload := []byte(frames[len(frames)-1])
		var data interface{}
		var deviceTime *time.Time
		if target.DataMode == types.DataModeRaw {
			data, deviceTime, err = decodeProducerRawPayload(payload, target)
		} else if target.DataMode == types.DataModeFilteredRaw {
			data, deviceTime, err = decodeProducerFilteredRawPayload(payload, target)
		} else {
			data, deviceTime, err = decodeProducerFilteredPayload(payload, target)
		}
		if err != nil {
			aggregator.UpdateError(target, err)
			continue
		}
		aggregator.UpdateData(target, data, deviceTime)
	}
}

func decodeProducerRawPayload(raw []byte, target SubscribeTarget) (interface{}, *time.Time, error) {
	if !json.Valid(raw) {
		return nil, nil, fmt.Errorf("raw payload is not valid JSON")
	}
	var root map[string]json.RawMessage
	if err := json.Unmarshal(raw, &root); err != nil {
		return nil, nil, fmt.Errorf("unmarshal raw producer payload: %w", err)
	}
	deviceRaw := root["raw"]
	if len(deviceRaw) == 0 {
		deviceRaw = json.RawMessage("null")
	}
	var parsed map[string]json.RawMessage
	if err := json.Unmarshal(root["parsed"], &parsed); err != nil {
		return deviceRaw, nil, nil
	}
	var deviceTimeValue string
	if err := json.Unmarshal(parsed["device_time"], &deviceTimeValue); err != nil || strings.TrimSpace(deviceTimeValue) == "" {
		return deviceRaw, nil, nil
	}
	deviceTime, err := parseMapperDeviceTime(deviceTimeValue)
	if err != nil {
		klog.Warningf("Invalid raw mapper device_time, using consumer receive time device_name=%s topic=%s device_time=%q: %v",
			target.DeviceName, target.Topic, deviceTimeValue, err)
		return deviceRaw, nil, nil
	}

	// Raw mode keeps the producer payload, but DataStub-owned time fields must
	// still use the UTC wire format used by SnapshotItem.DeviceTime.
	normalizedDeviceTime, err := json.Marshal(types.NewAPITime(*deviceTime).String())
	if err != nil {
		return nil, nil, fmt.Errorf("marshal normalized raw device_time: %w", err)
	}
	parsed["device_time"] = normalizedDeviceTime
	normalizedParsed, err := json.Marshal(parsed)
	if err != nil {
		return nil, nil, fmt.Errorf("marshal normalized raw parsed payload: %w", err)
	}
	root["parsed"] = normalizedParsed
	_, err = json.Marshal(root)
	if err != nil {
		return nil, nil, fmt.Errorf("marshal normalized raw payload: %w", err)
	}

	return deviceRaw, deviceTime, nil
}

func decodeProducerFilteredPayload(raw []byte, target SubscribeTarget) (interface{}, *time.Time, error) {
	var payload producerFilteredPayload
	if err := json.Unmarshal(raw, &payload); err != nil {
		return nil, nil, fmt.Errorf("unmarshal filtered payload: %w", err)
	}
	if len(payload.DeviceMsg) == 0 {
		return nil, nil, fmt.Errorf("filtered payload missing device_msg")
	}

	var deviceMsg interface{}
	if err := json.Unmarshal(payload.DeviceMsg, &deviceMsg); err != nil {
		return nil, nil, fmt.Errorf("unmarshal filtered device_msg: %w", err)
	}

	deviceTime, err := parseMapperDeviceTime(payload.DeviceTime)
	if err != nil {
		klog.Warningf("Invalid mapper device_time, using consumer receive time device_name=%s topic=%s device_time=%q: %v",
			target.DeviceName, target.Topic, payload.DeviceTime, err)
		now := time.Now().UTC()
		return deviceMsg, &now, nil
	}
	return deviceMsg, deviceTime, nil
}

func decodeProducerFilteredRawPayload(raw []byte, target SubscribeTarget) (interface{}, *time.Time, error) {
	var payload producerFilteredRawPayload
	if err := json.Unmarshal(raw, &payload); err != nil {
		return nil, nil, fmt.Errorf("unmarshal filtered+raw producer payload: %w", err)
	}
	if len(payload.DeviceMsg) == 0 {
		return nil, nil, fmt.Errorf("filtered+raw payload missing device_msg")
	}
	var deviceMsg interface{}
	if err := json.Unmarshal(payload.DeviceMsg, &deviceMsg); err != nil {
		return nil, nil, fmt.Errorf("unmarshal filtered+raw device_msg: %w", err)
	}
	deviceTime, err := parseMapperDeviceTime(payload.DeviceTime)
	if err != nil {
		klog.Warningf("Invalid mapper device_time, using consumer receive time device_name=%s topic=%s device_time=%q: %v",
			target.DeviceName, target.Topic, payload.DeviceTime, err)
		now := time.Now().UTC()
		deviceTime = &now
	}
	return filteredRawSnapshotData{deviceMsg: deviceMsg, deviceRaw: normalizeDeviceRaw(payload.DeviceRaw)}, deviceTime, nil
}

func normalizeDeviceRaw(data interface{}) json.RawMessage {
	raw, ok := data.(json.RawMessage)
	if !ok || len(raw) == 0 {
		return json.RawMessage("null")
	}
	return append(json.RawMessage(nil), raw...)
}

func parseMapperDeviceTime(value string) (*time.Time, error) {
	value = strings.TrimSpace(value)
	if value == "" {
		return nil, fmt.Errorf("device_time is empty")
	}
	layoutsWithZone := []string{
		time.RFC3339Nano,
		time.RFC3339,
	}
	for _, layout := range layoutsWithZone {
		parsed, err := time.Parse(layout, value)
		if err == nil {
			return &parsed, nil
		}
	}

	layoutsWithoutZone := []string{
		"2006-01-02 15:04:05.000000000",
		"2006-01-02 15:04:05.000000",
		"2006-01-02 15:04:05.000",
		"2006-01-02 15:04:05",
	}
	for _, layout := range layoutsWithoutZone {
		parsed, err := time.ParseInLocation(layout, value, time.UTC)
		if err == nil {
			return &parsed, nil
		}
	}
	return nil, fmt.Errorf("unsupported device_time format")
}

func isZmqTimeoutErr(err error) bool {
	errno := zmq.AsErrno(err)
	return errno == zmq.Errno(syscall.EAGAIN)
}

// 根据 topic 从云端注册表中查找生产者
func getProducerForTopic(query *url.Values) (*types.ProducerInfo, error) {
	return producerForQuery(context.Background(), *query)
}

func producerForQuery(ctx context.Context, query url.Values) (*types.ProducerInfo, error) {
	r := getRegistry()
	p, err := r.Addresses.Get(ctx, r.AddressKey(query))
	if err != nil {
		return nil, err
	}
	return &p, nil
}

func getProducerForTarget(target SubscribeTarget) (*types.ProducerInfo, error) {
	query := url.Values{}
	query.Set("device_name", target.DeviceName)
	query.Set("device_topic", target.Topic)
	return getProducerForTopic(&query)
}

func parseSubscribeTargets(appID string, query *url.Values) ([]SubscribeTarget, error) {
	if strings.TrimSpace(appID) == "" {
		return nil, fmt.Errorf("app_id is required")
	}
	for key := range *query {
		if key != "app_id" {
			return nil, fmt.Errorf("v1.4 subscribe only supports app_id")
		}
	}
	return getSubscribeTargetsForAppID(appID)
}

func hasLegacySubscribeParams(query *url.Values) bool {
	return strings.TrimSpace(query.Get("device_name")) != "" || strings.TrimSpace(query.Get("topic")) != ""
}

func parseLegacySubscribeTarget(query *url.Values) (SubscribeTarget, error) {
	for key := range *query {
		if key != "device_name" && key != "topic" {
			return SubscribeTarget{}, fmt.Errorf("legacy subscribe only supports device_name and topic")
		}
	}
	target := SubscribeTarget{
		DeviceName: strings.TrimSpace(query.Get("device_name")),
		Topic:      strings.TrimSpace(query.Get("topic")),
	}
	if target.DeviceName == "" {
		return SubscribeTarget{}, fmt.Errorf("device_name is required")
	}
	if target.Topic == "" {
		return SubscribeTarget{}, fmt.Errorf("topic is required")
	}
	return target, nil
}

func getSubscribeTargetsForAppID(appID string) ([]SubscribeTarget, error) {
	return subscriptionTargets(context.Background(), appID)
}

func subscriptionTargets(ctx context.Context, appID string) ([]SubscribeTarget, error) {
	r := getRegistry()
	subs, err := r.Subscriptions.Get(ctx, r.SubKey(url.Values{"app_id": {appID}}))
	if err != nil {
		return nil, fmt.Errorf("get app consumer subscriptions: %w", err)
	}

	targets := make([]SubscribeTarget, 0, len(subs))
	seen := make(map[string]struct{}, len(subs))
	for _, sub := range subs {
		if sub.AppID != appID {
			continue
		}
		target := SubscribeTarget{
			DeviceName: strings.TrimSpace(sub.DeviceName),
			Topic:      strings.TrimSpace(sub.DeviceTopic),
			DataMode:   sub.EffectiveDataMode(),
		}
		if target.DeviceName == "" || target.Topic == "" {
			return nil, fmt.Errorf("cached subscription has empty device_name or device_topic")
		}
		key := targetKey(target.DeviceName, target.Topic)
		if _, ok := seen[key]; ok {
			continue
		}
		seen[key] = struct{}{}
		targets = append(targets, target)
	}
	if len(targets) == 0 {
		return nil, fmt.Errorf("no cached subscriptions found for app_id=%s", appID)
	}
	return targets, nil
}

// 订阅到生产者的 ZeroMQ 发布
func subscribeToProducer(producer *types.ProducerInfo, subscribePrefix string) (*zmq.Socket, error) {
	sub, err := zmq.NewSocket(zmq.SUB)
	if err != nil {
		return nil, fmt.Errorf("new SUB socket: %w", err)
	}

	if err := sub.Connect(producer.DeviceAddress); err != nil {
		sub.Close()
		return nil, fmt.Errorf("connect %s: %w", producer.DeviceAddress, err)
	}
	if subscribePrefix == "" {
		subscribePrefix = consts.EmptyString
	}
	if err := sub.SetSubscribe(subscribePrefix); err != nil {
		sub.Close()
		return nil, fmt.Errorf("set subscribe: %w", err)
	}
	if err := sub.SetRcvtimeo(1 * time.Second); err != nil {
		sub.Close()
		return nil, fmt.Errorf("set recv timeout: %w", err)
	}

	return sub, nil
}

func targetKey(deviceName, topic string) string {
	return deviceName + "\x00" + topic
}

func effectiveTargetDataMode(target SubscribeTarget) string {
	if target.DataMode == "" {
		return types.DataModeFiltered
	}
	return target.DataMode
}

func appTopic(deviceName, topic, appID string) string {
	return fmt.Sprintf("%s/%s/%s", deviceName, topic, appID)
}

func legacyRawTopic(deviceName, topic string) string {
	return fmt.Sprintf("%s/%s/__raw__", deviceName, topic)
}

func main() {
	// 加载配置文件
	var err error
	config, err = loadConfig()
	if err != nil {
		klog.Fatalf("Failed to load config: %v", err)
		os.Exit(1)
	}
	if err := config.RegistryClient.Validate(); err != nil {
		klog.Fatalf("Invalid registry_client config: %v", err)
	}
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer cancel()
	serviceContext = ctx
	r := getRegistry()
	defer r.Close()
	klog.Infof("datastub-consumer version: %s, build time: %s", Version, BuildTime)
	klog.Infof("Configuration loaded successfully, cloud registry URL: %s, address: %s, port: %d", config.CloudRegistryURL, config.Address, config.Port)

	// 处理订阅请求的接口
	http.HandleFunc("/subscribe", handleSubscribeRequest)

	addr := fmt.Sprintf("%s:%d", config.Address, config.Port)
	klog.Infof("Starting datastub-consumer server at %v", addr)
	server := &http.Server{Addr: addr, ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		server.Shutdown(shutdown)
	}()
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		klog.Errorf("consumer server: %v", err)
	}
}
