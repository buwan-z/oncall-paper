package main

import (
	"context"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/fudan-se/kubeedge/datastub/consts"
	pb "github.com/fudan-se/kubeedge/datastub/datastub-producer/v1beta1"
	"github.com/fudan-se/kubeedge/datastub/types"
	"google.golang.org/grpc"
	"k8s.io/klog/v2"
)

// Server 是实现 gRPC 服务接口的结构体
type Server struct {
	pb.UnimplementedDataStubServiceServer
}

// 准备Unix Socket
func prepareUnixSocket(sockPath string) error {
	// if the socket file parent directory does not exist, create it
	if err := os.MkdirAll(filepath.Dir(sockPath), 0755); err != nil {
		return fmt.Errorf("failed to create directory for socket: %w", err)
	}

	// if the socket file already exists, remove it
	if _, err := os.Stat(sockPath); err == nil {
		if err := os.Remove(sockPath); err != nil {
			return fmt.Errorf("failed to remove existing socket file: %w", err)
		}
	}

	return nil
}

// 启动 gRPC 服务器来接收设备数据
func startGRPCServer() {
	socketPath := consts.SocketPath
	if err := prepareUnixSocket(socketPath); err != nil {
		klog.Fatalf("Failed to prepare socket: %v", err)
		os.Exit(1)
	}

	listener, err := net.Listen("unix", socketPath) // 使用 Unix Socket 监听
	if err != nil {
		klog.Fatalf("Failed to start gRPC server: %v", err)
		os.Exit(1)
	}
	defer listener.Close()

	// 设置文件权限，确保客户端能访问
	if err := os.Chmod(socketPath, 0777); err != nil {
		klog.Fatalf("Failed to chmod on %s: %v", socketPath, err)
		os.Exit(1)
	}
	grpcServer := grpc.NewServer()
	pb.RegisterDataStubServiceServer(grpcServer, &Server{})

	klog.Infof("gRPC server is listening on Unix Socket %s", socketPath)

	if err := grpcServer.Serve(listener); err != nil {
		klog.Fatalf("Failed to serve gRPC server: %v", err)
		os.Exit(1)
	}
}

func (s *Server) PushDeviceData(ctx context.Context, req *pb.PushDeviceDataRequest) (*pb.PushDeviceDataResponse, error) {
	deviceName := req.Device.Name
	topic := consts.PropertyTopicPrefix + req.Property.Name

	klog.V(4).Infof("Received data from device %s, topic %s", deviceName, topic)
	if err := publishDevicePayload(ctx, ChannelStructured, deviceName, topic, []byte(req.Property.Value)); err != nil {
		return nil, err
	}
	return &pb.PushDeviceDataResponse{}, nil
}

func (s *Server) PushDeviceEvent(ctx context.Context, req *pb.PushDeviceEventRequest) (*pb.PushDeviceEventResponse, error) {
	deviceName := req.Device.Name
	topic := consts.EventTopicPrefix + req.Event.Name
	channelName := config.ChannelForEvent(req.Event.Name)

	klog.V(4).Infof("Received event from device %s, topic %s routed to %s", deviceName, topic, channelName)
	if err := publishDevicePayload(ctx, channelName, deviceName, topic, req.Event.Payload); err != nil {
		return nil, err
	}
	return &pb.PushDeviceEventResponse{}, nil
}

func publishDevicePayload(ctx context.Context, channelName, deviceName, topic string, raw []byte) error {
	worker, exists := publishers[channelName]
	if !exists || worker == nil {
		return fmt.Errorf("PUB worker for %s channel is not initialized", channelName)
	}
	channel := config.Channel(channelName)
	registerProducer(deviceName, topic, channel.Port)
	consumers := getConsumersForTopic(ctx, deviceName, topic)
	publications := buildPublications(deviceName, topic, raw, consumers)
	outcome, err := worker.publish(ctx, publications)
	if err != nil {
		return fmt.Errorf("publish device payload: %w", err)
	}
	if outcome.Dropped {
		klog.Warningf("Dropped newest %s event due to full queue device=%s topic=%s queue_size=%d dropped_total=%d",
			channelName, deviceName, topic, len(worker.jobs), worker.dropped.Load())
	}
	return nil
}

func buildPublications(deviceName, topic string, raw []byte, consumers []types.ConsumerSubscription) []publication {
	publications := []publication{{topic: rawTopic(deviceName, topic), payload: raw}}
	filteredByFields := make(map[string][]byte)
	for _, app := range consumers {
		if app.EffectiveDataMode() == types.DataModeRaw {
			continue
		}
		key := fieldsCacheKey(app.DeviceFields)
		filtered, ok := filteredByFields[key]
		if !ok {
			filtered = filterH2905Payload(raw, app.DeviceFields, filterLogContext{
				DeviceName: deviceName,
				Topic:      topic,
				AppID:      app.AppID,
			})
			filteredByFields[key] = filtered
		}
		if app.EffectiveDataMode() == types.DataModeFilteredRaw {
			filtered = filterRawH2905Payload(raw, app.DeviceFields, filterLogContext{
				DeviceName: deviceName,
				Topic:      topic,
				AppID:      app.AppID,
			})
		}
		specificTopic := fmt.Sprintf("%s/%s/%s", deviceName, topic, app.AppID)
		publications = append(publications, publication{topic: specificTopic, payload: filtered})
	}
	return publications
}

func fieldsCacheKey(fields []string) string {
	normalized := types.NormalizeDeviceFields(fields)
	sort.Strings(normalized)
	return strings.Join(normalized, "\x00")
}

func rawTopic(deviceName, topic string) string {
	return fmt.Sprintf("%s/%s/__raw__", deviceName, topic)
}
