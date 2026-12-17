package main

import (
	"context"
	"log"
	"net"
	"time"

	pb "github.com/fudan-se/kubeedge/datastub/datastub-producer/v1beta1"
	"google.golang.org/grpc"
	"google.golang.org/protobuf/types/known/timestamppb"
)

func main() {
	// Dial Unix Socket
	conn, err := grpc.Dial(
		"/Users/zbx/Desktop/KubeEdge/data/ds.sock",
		grpc.WithInsecure(),
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return net.Dial("unix", "/Users/zbx/Desktop/KubeEdge/data/ds.sock")
		}),
	)
	if err != nil {
		log.Fatalf("Dial error: %v", err)
	}
	defer conn.Close()

	client := pb.NewDataStubServiceClient(conn)

	// 构造请求
	req := &pb.PushDeviceDataRequest{
		Device: &pb.Device{
			Name:      "light1",
			ModelName: "lightModel",
		},
		Property: &pb.DeviceProperty{
			Name:      "temperature",
			Value:     "30.5",
			Type:      "FLOAT",
			Timestamp: timestamppb.New(time.Now()),
		},
	}

	// 发送
	if _, err := client.PushDeviceData(context.Background(), req); err != nil {
		log.Fatalf("PushDeviceData failed: %v", err)
	}
	log.Println("✅ PushDeviceData succeeded")
}
