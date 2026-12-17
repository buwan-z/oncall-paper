// push_event.go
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
	// 1. 拨号到 Unix Socket
	conn, err := grpc.Dial(
		"/Users/zbx/Desktop/KubeEdge/data/ds.sock",
		grpc.WithInsecure(),
		grpc.WithContextDialer(func(ctx context.Context, addr string) (net.Conn, error) {
			return net.Dial("unix", addr)
		}),
	)
	if err != nil {
		log.Fatalf("dial error: %v", err)
	}
	defer conn.Close()

	client := pb.NewDataStubServiceClient(conn)

	// 2. 构造 PushDeviceEventRequest
	req := &pb.PushDeviceEventRequest{
		Device: &pb.Device{
			Name:      "light1",
			ModelName: "lightModel",
		},
		Event: &pb.DeviceEvent{
			Name:      "getTarget",
			Payload:   []byte(`{"fo":"ber"}`),
			Timestamp: timestamppb.New(time.Now()),
		},
	}

	// 3. 调用 PushDeviceEvent
	if _, err := client.PushDeviceEvent(context.Background(), req); err != nil {
		log.Fatalf("PushDeviceEvent failed: %v", err)
	}
	log.Println("PushDeviceEvent OK")
}
