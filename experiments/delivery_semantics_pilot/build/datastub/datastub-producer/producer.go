package main

import (
	"context"
	"flag"
	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"os"
	"os/signal"
	"syscall"
	"time"

	"k8s.io/klog/v2"
)

var (
	Version   string
	BuildTime string
	config    Config
)

func main() {
	klog.InitFlags(nil)
	flag.Parse()
	klog.Infof("datastub-producer version: %s, build time: %s", Version, BuildTime)

	// 加载配置文件
	var err error
	config, err = loadConfig()
	if err != nil {
		klog.Fatalf("Failed to load config: %v", err)
		os.Exit(1)
	}
	if err := config.ParseAndValidate(); err != nil {
		klog.Fatalf("Invalid config: %v", err)
		os.Exit(1)
	}

	klog.Infof("Configuration loaded successfully")
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer cancel()
	registry = registryclient.NewService(ctx, config.CloudRegistryURL, config.RegistryClient, config.parsedKeepaliveInterval)
	defer registry.Close()
	go func() {
		t := time.NewTicker(time.Minute)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				klog.Infof("producer skipped_app_policy_samples=%d", skippedPolicies.Load())
			}
		}
	}()
	klog.Infof("Cloud registry URL: %s", config.CloudRegistryURL)
	publishers, err = startPublisherWorkers(config.parsedChannels)
	if err != nil {
		klog.Fatalf("Failed to start PUB workers: %v", err)
	}
	for _, channelName := range []string{ChannelStructured, ChannelStream, ChannelLidar} {
		channel := config.Channel(channelName)
		klog.Infof("%s PUB worker is listening on tcp://*:%d", channelName, channel.Port)
	}
	klog.Infof("Starting datastub-producer...")

	// 启动 gRPC 服务器来接收设备数据
	go startGRPCServer()

	// 阻塞主线程，保持程序运行
	<-ctx.Done()
}
