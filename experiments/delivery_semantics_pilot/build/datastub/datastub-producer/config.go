package main

import (
	"fmt"
	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"net"
	"os"
	"strings"
	"time"

	"gopkg.in/yaml.v2"
)

const (
	ChannelStructured = "structured"
	ChannelStream     = "stream"
	ChannelLidar      = "lidar"

	OverflowBackpressure = "backpressure"
	OverflowDropNewest   = "drop_newest"
)

type PublisherChannelConfig struct {
	Port           int      `yaml:"port"`
	QueueSize      int      `yaml:"queue_size"`
	OverflowPolicy string   `yaml:"overflow_policy"`
	EventNames     []string `yaml:"event_names"`
}

type PublisherChannelsConfig struct {
	Structured PublisherChannelConfig `yaml:"structured"`
	Stream     PublisherChannelConfig `yaml:"stream"`
	Lidar      PublisherChannelConfig `yaml:"lidar"`
}

type Config struct {
	RegistryClient    registryclient.Config `yaml:"registry_client"`
	CloudRegistryURL  string                `yaml:"cloud_registry_url"`
	KeepaliveInterval string                `yaml:"keepalive_interval"`
	// PublisherPort is retained only to load pre-0.3.4 configuration. New
	// deployments must define publisher_channels.
	PublisherPort           int                     `yaml:"publisher_port"`
	PublisherChannels       PublisherChannelsConfig `yaml:"publisher_channels"`
	parsedKeepaliveInterval time.Duration
	parsedChannels          map[string]PublisherChannelConfig
	eventChannels           map[string]string
	nodeIP                  string
}

type RegisterProducerResponse struct {
	Success bool   `json:"success"`
	Message string `json:"message"`
	Error   string `json:"error,omitempty"`
}

func defaultPublisherChannels(structuredPort int) PublisherChannelsConfig {
	return PublisherChannelsConfig{
		Structured: PublisherChannelConfig{Port: structuredPort, QueueSize: 5000, OverflowPolicy: OverflowBackpressure},
		Stream: PublisherChannelConfig{
			Port: 20001, QueueSize: 500, OverflowPolicy: OverflowDropNewest,
			EventNames: []string{"report_streams"},
		},
		Lidar: PublisherChannelConfig{
			Port: 20002, QueueSize: 500, OverflowPolicy: OverflowDropNewest,
			EventNames: []string{"report_lidar"},
		},
	}
}

func (c *Config) ParseAndValidate() error {
	if err := c.RegistryClient.Validate(); err != nil {
		return err
	}
	if c.CloudRegistryURL == "" {
		return fmt.Errorf("cloud_registry_url is required")
	}
	if c.KeepaliveInterval == "" {
		return fmt.Errorf("keepalive_interval is required")
	}
	if _, err := time.ParseDuration(c.KeepaliveInterval); err != nil {
		return fmt.Errorf("invalid keepalive_interval: %v", err)
	}
	nodeIP := strings.TrimSpace(os.Getenv("NODE_IP"))
	parsedNodeIP := net.ParseIP(nodeIP)
	if parsedNodeIP == nil || parsedNodeIP.To4() == nil || parsedNodeIP.IsLoopback() || parsedNodeIP.IsUnspecified() {
		return fmt.Errorf("NODE_IP must be a non-loopback IPv4 address, got %q", nodeIP)
	}

	legacyPort := c.PublisherPort
	if legacyPort == 0 {
		legacyPort = defaultPublisherPort
	}
	if legacyPort < 1 || legacyPort > 65535 {
		return fmt.Errorf("publisher_port must be between 1 and 65535")
	}
	if c.PublisherChannels.Structured.Port == 0 && c.PublisherChannels.Stream.Port == 0 && c.PublisherChannels.Lidar.Port == 0 {
		c.PublisherChannels = defaultPublisherChannels(legacyPort)
	}

	channels := map[string]PublisherChannelConfig{
		ChannelStructured: c.PublisherChannels.Structured,
		ChannelStream:     c.PublisherChannels.Stream,
		ChannelLidar:      c.PublisherChannels.Lidar,
	}
	ports := make(map[int]string, len(channels))
	eventChannels := make(map[string]string)
	for name, channel := range channels {
		if channel.Port < 1 || channel.Port > 65535 {
			return fmt.Errorf("publisher_channels.%s.port must be between 1 and 65535", name)
		}
		if previous, exists := ports[channel.Port]; exists {
			return fmt.Errorf("publisher channel port %d is shared by %s and %s", channel.Port, previous, name)
		}
		ports[channel.Port] = name
		if channel.QueueSize < 1 {
			return fmt.Errorf("publisher_channels.%s.queue_size must be greater than 0", name)
		}
		if name == ChannelStructured && channel.OverflowPolicy != OverflowBackpressure {
			return fmt.Errorf("structured channel overflow_policy must be %q", OverflowBackpressure)
		}
		if name != ChannelStructured && channel.OverflowPolicy != OverflowDropNewest {
			return fmt.Errorf("%s channel overflow_policy must be %q", name, OverflowDropNewest)
		}
		if name == ChannelStructured && len(channel.EventNames) != 0 {
			return fmt.Errorf("structured channel must not define event_names")
		}
		for _, rawName := range channel.EventNames {
			eventName := strings.TrimSpace(rawName)
			if eventName == "" {
				return fmt.Errorf("publisher_channels.%s contains an empty event name", name)
			}
			if previous, exists := eventChannels[eventName]; exists {
				return fmt.Errorf("event %q is assigned to both %s and %s channels", eventName, previous, name)
			}
			eventChannels[eventName] = name
		}
	}

	c.PublisherPort = channels[ChannelStructured].Port
	c.parsedChannels = channels
	c.eventChannels = eventChannels
	c.parsedKeepaliveInterval, _ = time.ParseDuration(c.KeepaliveInterval)
	c.nodeIP = parsedNodeIP.To4().String()
	return nil
}

func (c Config) ChannelForEvent(eventName string) string {
	if channel, exists := c.eventChannels[eventName]; exists {
		return channel
	}
	return ChannelStructured
}

func (c Config) Channel(name string) PublisherChannelConfig {
	return c.parsedChannels[name]
}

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

func getLocalIP() (string, error) {
	if config.nodeIP == "" {
		return "", fmt.Errorf("NODE_IP was not initialized")
	}
	return config.nodeIP, nil
}
