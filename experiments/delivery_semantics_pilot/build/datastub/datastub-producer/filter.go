package main

import (
	"encoding/json"
	"strings"

	"github.com/fudan-se/kubeedge/datastub/types"
	"k8s.io/klog/v2"
)

type filterLogContext struct {
	DeviceName string
	Topic      string
	AppID      string
}

type h2905FilteredPayload struct {
	DeviceMsg  map[string]interface{} `json:"device_msg"`
	DeviceTime string                 `json:"device_time,omitempty"`
}

type h2905FilteredRawPayload struct {
	DeviceMsg  map[string]interface{} `json:"device_msg"`
	DeviceRaw  json.RawMessage        `json:"device_raw"`
	DeviceTime string                 `json:"device_time,omitempty"`
}

// filterH2905Payload extracts simple business fields from parsed.device_msg.
func filterH2905Payload(raw []byte, fields []string, ctx filterLogContext) []byte {
	deviceMsg, deviceTime := extractH2905Payload(raw, fields, ctx)
	out, err := json.Marshal(h2905FilteredPayload{
		DeviceMsg:  deviceMsg,
		DeviceTime: deviceTime,
	})
	if err != nil {
		klog.Errorf("Failed to marshal filtered h2905 payload device_name=%s topic=%s app_id=%s fields=%v: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
		return []byte(`{"device_msg":{}}`)
	}
	return out
}

// filterRawH2905Payload keeps projected business fields and the mapper root
// raw value in one publication so a consumer never joins mismatched samples.
func filterRawH2905Payload(raw []byte, fields []string, ctx filterLogContext) []byte {
	deviceMsg, deviceTime := extractH2905Payload(raw, fields, ctx)
	deviceRaw := extractRawPayload(raw)
	out, err := json.Marshal(h2905FilteredRawPayload{
		DeviceMsg:  deviceMsg,
		DeviceRaw:  deviceRaw,
		DeviceTime: deviceTime,
	})
	if err != nil {
		klog.Errorf("Failed to marshal filtered+raw h2905 payload device_name=%s topic=%s app_id=%s: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, err)
		return []byte(`{"device_msg":{},"device_raw":null}`)
	}
	return out
}

// extractRawPayload returns exactly the mapper root raw field. A missing or
// malformed root uses JSON null so the wire schema remains explicit.
func extractRawPayload(raw []byte) json.RawMessage {
	var root map[string]json.RawMessage
	if err := json.Unmarshal(raw, &root); err != nil {
		return json.RawMessage("null")
	}
	value, ok := root["raw"]
	if !ok || len(value) == 0 {
		return json.RawMessage("null")
	}
	return append(json.RawMessage(nil), value...)
}

func extractH2905Payload(raw []byte, fields []string, ctx filterLogContext) (map[string]interface{}, string) {
	result := make(map[string]interface{})

	var root map[string]json.RawMessage
	if err := json.Unmarshal(raw, &root); err != nil {
		klog.Errorf("Invalid h2905 mapper payload JSON device_name=%s topic=%s app_id=%s fields=%v: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
		return result, ""
	}

	parsedRaw, ok := root["parsed"]
	if !ok {
		klog.Warningf("h2905 mapper payload missing parsed device_name=%s topic=%s app_id=%s fields=%v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
		return result, ""
	}

	var parsed map[string]json.RawMessage
	if err := json.Unmarshal(parsedRaw, &parsed); err != nil {
		klog.Errorf("Invalid h2905 parsed object device_name=%s topic=%s app_id=%s fields=%v: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
		return result, ""
	}

	deviceTime := readJSONString(parsed["device_time"])
	if strings.TrimSpace(deviceTime) == "" {
		klog.Warningf("h2905 mapper payload missing parsed.device_time device_name=%s topic=%s app_id=%s fields=%v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
	}

	deviceMsgRaw, ok := parsed["device_msg"]
	if !ok {
		klog.Warningf("h2905 mapper payload missing parsed.device_msg device_name=%s topic=%s app_id=%s fields=%v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
		return result, deviceTime
	}

	deviceMsg, ok := decodeDeviceMsg(deviceMsgRaw, ctx, fields)
	if !ok {
		return result, deviceTime
	}

	normalizedFields := types.NormalizeDeviceFields(fields)
	if len(normalizedFields) == 0 {
		klog.Warningf("No h2905 fields configured, sending empty device_msg device_name=%s topic=%s app_id=%s fields=%v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
		return result, deviceTime
	}

	selected, err := types.SelectDeviceFields(deviceMsg, normalizedFields)
	if err != nil {
		klog.Errorf("Invalid h2905 field patterns device_name=%s topic=%s app_id=%s fields=%v: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
		return result, deviceTime
	}
	result = selected
	if len(result) == 0 {
		klog.Warningf("No h2905 fields matched, sending empty device_msg device_name=%s topic=%s app_id=%s fields=%v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
	}
	return result, deviceTime
}

func decodeDeviceMsg(raw json.RawMessage, ctx filterLogContext, fields []string) (map[string]interface{}, bool) {
	var msgString string
	if err := json.Unmarshal(raw, &msgString); err == nil {
		if strings.TrimSpace(msgString) == "" {
			klog.Warningf("h2905 parsed.device_msg is empty string device_name=%s topic=%s app_id=%s fields=%v",
				ctx.DeviceName, ctx.Topic, ctx.AppID, fields)
			return nil, false
		}
		var msg map[string]interface{}
		if err := json.Unmarshal([]byte(msgString), &msg); err != nil {
			klog.Errorf("h2905 parsed.device_msg string is not valid JSON device_name=%s topic=%s app_id=%s fields=%v: %v",
				ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
			return nil, false
		}
		return msg, true
	}

	var msg map[string]interface{}
	if err := json.Unmarshal(raw, &msg); err != nil {
		klog.Errorf("h2905 parsed.device_msg is neither JSON string nor object device_name=%s topic=%s app_id=%s fields=%v: %v",
			ctx.DeviceName, ctx.Topic, ctx.AppID, fields, err)
		return nil, false
	}
	return msg, true
}

func readJSONString(raw json.RawMessage) string {
	if len(raw) == 0 {
		return ""
	}
	var value string
	if err := json.Unmarshal(raw, &value); err != nil {
		return ""
	}
	return value
}
