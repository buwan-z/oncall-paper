package main

import (
	"strings"
	"testing"
)

func testConfig() Config {
	return Config{
		CloudRegistryURL:  "http://registry.example:7141",
		KeepaliveInterval: "1m",
	}
}

func TestConfigDefaultsPublisherChannels(t *testing.T) {
	t.Setenv("NODE_IP", "10.192.48.41")
	config := testConfig()
	if err := config.ParseAndValidate(); err != nil {
		t.Fatal(err)
	}
	if config.Channel(ChannelStructured).Port != 20000 || config.Channel(ChannelStream).Port != 20001 || config.Channel(ChannelLidar).Port != 20002 {
		t.Fatalf("unexpected default channels: %#v", config.parsedChannels)
	}
	if config.ChannelForEvent("report_streams") != ChannelStream || config.ChannelForEvent("report_lidar") != ChannelLidar || config.ChannelForEvent("other") != ChannelStructured {
		t.Fatalf("unexpected event routing: %#v", config.eventChannels)
	}
}

func TestConfigRejectsInvalidPublisherPort(t *testing.T) {
	t.Setenv("NODE_IP", "10.192.48.41")
	config := testConfig()
	config.PublisherPort = 70000
	if err := config.ParseAndValidate(); err == nil {
		t.Fatal("expected invalid publisher port error")
	}
}

func TestConfigRejectsDuplicateChannelPortAndEvent(t *testing.T) {
	t.Setenv("NODE_IP", "10.192.48.41")
	base := testConfig()
	base.PublisherChannels = defaultPublisherChannels(20000)
	base.PublisherChannels.Lidar.Port = 20001
	if err := base.ParseAndValidate(); err == nil {
		t.Fatal("expected duplicate port error")
	}
	base.PublisherChannels = defaultPublisherChannels(20000)
	base.PublisherChannels.Lidar.EventNames = []string{"report_streams"}
	if err := base.ParseAndValidate(); err == nil {
		t.Fatal("expected duplicate event error")
	}
}

func TestConfigUsesNodeIPForDisconnectedNetworks(t *testing.T) {
	for _, nodeIP := range []string{"10.192.48.41", "172.17.0.2"} {
		t.Run(nodeIP, func(t *testing.T) {
			t.Setenv("NODE_IP", nodeIP)
			config := testConfig()
			if err := config.ParseAndValidate(); err != nil {
				t.Fatal(err)
			}
			if config.nodeIP != nodeIP {
				t.Fatalf("nodeIP = %q, want %q", config.nodeIP, nodeIP)
			}
		})
	}
}

func TestConfigRejectsInvalidNodeIP(t *testing.T) {
	for _, nodeIP := range []string{"", "not-an-ip", "::1", "127.0.0.1", "0.0.0.0"} {
		t.Run(nodeIP, func(t *testing.T) {
			t.Setenv("NODE_IP", nodeIP)
			config := testConfig()
			err := config.ParseAndValidate()
			if err == nil || !strings.Contains(err.Error(), "NODE_IP") {
				t.Fatalf("ParseAndValidate() error = %v, want NODE_IP validation error", err)
			}
		})
	}
}
