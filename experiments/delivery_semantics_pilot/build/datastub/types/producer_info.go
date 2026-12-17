package types

type ProducerInfo struct {
	DeviceName         string  `json:"device_name"`
	DeviceTopic        string  `json:"device_topic"`
	DeviceAddress      string  `json:"device_address"`
	LastRegisteredTime APITime `json:"last_registered_time"`
}
