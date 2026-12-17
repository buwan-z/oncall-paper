package main

import (
	"context"
	"fmt"
	"runtime"
	"sync/atomic"

	zmq "github.com/pebbe/zmq4"
)

const defaultPublisherPort = 20000

type zmqMessageSender interface {
	SendMessage(parts ...interface{}) (total int, err error)
}

type publication struct {
	topic   string
	payload []byte
}

type publishJob struct {
	ctx          context.Context
	publications []publication
	result       chan error
}

type publishOutcome struct {
	Dropped bool
}

// publisherWorker is the only owner of one channel's PUB socket.
type publisherWorker struct {
	channel        string
	overflowPolicy string
	jobs           chan publishJob
	dropped        atomic.Uint64
}

var publishers map[string]*publisherWorker

func startPublisherWorkers(channels map[string]PublisherChannelConfig) (map[string]*publisherWorker, error) {
	workers := make(map[string]*publisherWorker, len(channels))
	for _, name := range []string{ChannelStructured, ChannelStream, ChannelLidar} {
		channel := channels[name]
		worker, err := startPublisherWorker(name, channel)
		if err != nil {
			return nil, err
		}
		workers[name] = worker
	}
	return workers, nil
}

func startPublisherWorker(channelName string, channel PublisherChannelConfig) (*publisherWorker, error) {
	worker := &publisherWorker{
		channel:        channelName,
		overflowPolicy: channel.OverflowPolicy,
		jobs:           make(chan publishJob, channel.QueueSize),
	}
	ready := make(chan error, 1)
	go func() {
		runtime.LockOSThread()
		defer runtime.UnlockOSThread()

		socket, err := zmq.NewSocket(zmq.PUB)
		if err == nil {
			err = socket.Bind(fmt.Sprintf("tcp://*:%d", channel.Port))
		}
		if err != nil {
			if socket != nil {
				socket.Close()
			}
			ready <- fmt.Errorf("bind %s PUB socket tcp://*:%d: %w", channelName, channel.Port, err)
			return
		}
		defer socket.Close()
		ready <- nil
		worker.run(socket)
	}()
	if err := <-ready; err != nil {
		return nil, err
	}
	return worker, nil
}

func newPublisherWorkerForTest(channel string, policy string, sender zmqMessageSender, capacity int) *publisherWorker {
	worker := &publisherWorker{channel: channel, overflowPolicy: policy, jobs: make(chan publishJob, capacity)}
	go worker.run(sender)
	return worker
}

func (w *publisherWorker) run(sender zmqMessageSender) {
	for job := range w.jobs {
		if err := job.ctx.Err(); err != nil {
			job.result <- err
			continue
		}
		var err error
		for _, message := range job.publications {
			if _, err = sender.SendMessage(message.topic, message.payload); err != nil {
				err = fmt.Errorf("publish %s on %s channel: %w", message.topic, w.channel, err)
				break
			}
		}
		job.result <- err
	}
}

func (w *publisherWorker) publish(ctx context.Context, publications []publication) (publishOutcome, error) {
	if len(publications) == 0 {
		return publishOutcome{}, nil
	}
	job := publishJob{ctx: ctx, publications: publications, result: make(chan error, 1)}
	if w.overflowPolicy == OverflowDropNewest {
		select {
		case w.jobs <- job:
		default:
			w.dropped.Add(1)
			return publishOutcome{Dropped: true}, nil
		}
	} else {
		select {
		case w.jobs <- job:
		case <-ctx.Done():
			return publishOutcome{}, fmt.Errorf("enqueue %s publish job: %w", w.channel, ctx.Err())
		}
	}
	select {
	case err := <-job.result:
		return publishOutcome{}, err
	case <-ctx.Done():
		return publishOutcome{}, fmt.Errorf("wait for %s publish job: %w", w.channel, ctx.Err())
	}
}

var _ zmqMessageSender = (*zmq.Socket)(nil)
