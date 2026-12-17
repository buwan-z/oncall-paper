// Isolated, low-load real DataStub capture; no Kubernetes or production access.
package main

import (
 "context"
 "encoding/json"
 "flag"
 "fmt"
 "net"
 "net/http"
 "os"
 "os/exec"
 "path/filepath"
 "strconv"
 "strings"
 "sync"
 "sync/atomic"
 "time"

 pb "github.com/fudan-se/kubeedge/datastub/datastub-producer/v1beta1"
 "github.com/gorilla/websocket"
 "google.golang.org/grpc"
)

func docker(args ...string) (string,error) { c,cancel:=context.WithTimeout(context.Background(),20*time.Second); defer cancel(); b,e:=exec.CommandContext(c,"docker",args...).CombinedOutput(); return strings.TrimSpace(string(b)),e }
func must(args ...string) string { s,e:=docker(args...); if e!=nil {panic(fmt.Sprintf("docker %v: %v %s",args,e,s))}; return s }
func save(path string,v interface{}) { b,e:=json.MarshalIndent(v,"","  "); if e!=nil {panic(e)}; if e=os.WriteFile(path,append(b,'\n'),0644);e!=nil{panic(e)} }
type store struct {sync.Mutex; rows []map[string]interface{} }
func(s *store)add(r map[string]interface{}){s.Lock();s.rows=append(s.rows,r);s.Unlock()}
func(s *store)all()[]map[string]interface{}{s.Lock();defer s.Unlock();return append([]map[string]interface{}{},s.rows...)}

func main(){
 out:=flag.String("output","capture","output directory");firstApp:=flag.String("first-app","a","first app ID, white fields");secondApp:=flag.String("second-app","ab","second app ID, black fields");flag.Parse(); if err:=os.MkdirAll(*out,0755);err!=nil{panic(err)}
 begun:=time.Now(); var phase atomic.Value;phase.Store("setup"); var changed,outage atomic.Bool
 now:=func()float64{return time.Since(begun).Seconds()}
 events,ledger,requests:=&store{},&store{},&store{}
 stage:=func(p string){phase.Store(p);events.add(map[string]interface{}{"elapsed":now(),"phase":p,"kind":"phase_started"})}
 suffix:=strconv.FormatInt(time.Now().UnixNano(),36); network,pname,cname:="dspilot-"+suffix,"dspilot-p-"+suffix,"dspilot-c-"+suffix
 fixture:=filepath.Join(*out,"fixture"); if err:=os.MkdirAll(filepath.Join(fixture,"socket"),0777);err!=nil{panic(err)};fixture,_=filepath.Abs(fixture)
 apps:=[]string{"nf","nr","nc",*firstApp,*secondApp,"cf"}
 mode:=func(app string)string{if app=="nr"{return "raw"};if app=="nc" || (app=="cf"&&changed.Load()){return "filtered+raw"};return "filtered"}
 fields:=func(app string)[]string{if app==*firstApp{return []string{"sequence","white"}};if app==*secondApp{return []string{"sequence","black"}};return []string{"sequence","white"}}
 sub:=func(app,device string)map[string]interface{}{s:=map[string]interface{}{"app_id":app,"device_name":device,"device_topic":"event_tick","data_mode":mode(app)};if mode(app)!="raw"{s["device_fields"]=fields(app)};return s}
 must("network","create",network);defer docker("network","rm",network)
 var networks []struct{IPAM struct{Config []struct{Gateway string}}};json.Unmarshal([]byte(must("network","inspect",network)),&networks); gateway:=networks[0].IPAM.Config[0].Gateway
 var reg sync.Map
 ln,e:=net.Listen("tcp","0.0.0.0:0");if e!=nil{panic(e)}
 registryURL:=fmt.Sprintf("http://%s:%d",gateway,ln.Addr().(*net.TCPAddr).Port)
 httpServer:=&http.Server{ReadHeaderTimeout:time.Second,Handler:http.HandlerFunc(func(w http.ResponseWriter,r *http.Request){
   row:=map[string]interface{}{"elapsed":now(),"phase":phase.Load(),"path":r.URL.Path,"query":r.URL.RawQuery,"changed":changed.Load()};status:=200; defer func(){row["status"]=status;requests.add(row)}()
   if outage.Load(){status=503;http.Error(w,"controlled isolated outage",503);return};w.Header().Set("Content-Type","application/json")
   switch r.URL.Path{
   case "/register_producer_address": var p map[string]interface{};if json.NewDecoder(r.Body).Decode(&p)!=nil{status=400;http.Error(w,"invalid",400);return};reg.Store(fmt.Sprint(p["device_name"])+"/"+fmt.Sprint(p["device_topic"]),p);json.NewEncoder(w).Encode(map[string]bool{"success":true})
   case "/get_producer_address":p,ok:=reg.Load(r.URL.Query().Get("device_name")+"/"+r.URL.Query().Get("device_topic"));if !ok{status=404;http.NotFound(w,r);return};json.NewEncoder(w).Encode(p)
   case "/get_consumer_subscriptions":var result []map[string]interface{};app:=r.URL.Query().Get("app_id");if app!=""{result=append(result,sub(app,"d0"));if app=="nf"{result=append(result,sub(app,"d1"))}}else{device:=r.URL.Query().Get("device_name");for _,a:=range apps{if device=="d0"||a=="nf"{result=append(result,sub(a,device))}}};row["response"]=result;json.NewEncoder(w).Encode(result)
   default:status=404;http.NotFound(w,r)
   }
 })};go httpServer.Serve(ln);defer httpServer.Close()
 os.WriteFile(filepath.Join(fixture,"producer.yaml"),[]byte(fmt.Sprintf("cloud_registry_url: %s\nkeepalive_interval: 1m\npublisher_port: 20000\n",registryURL)),0644)
 os.WriteFile(filepath.Join(fixture,"consumer.yaml"),[]byte(fmt.Sprintf("cloud_registry_url: %s\naddress: 0.0.0.0\nport: 9511\n",registryURL)),0644)
 common:=[]string{"--cpus","0.5","--memory","256m","--pids-limit","128","--network",network,"--label","purpose=delivery-semantics-isolated-pilot"}
 pargs:=append([]string{"run","--pull=never","-d","--name",pname},common...);pargs=append(pargs,"--entrypoint","sh","-v",filepath.Join(fixture,"producer.yaml")+":/app/config.yaml:ro","-v",filepath.Join(fixture,"socket")+":/etc/kubeedge","privreg.com:8443/huajuan6848/fdke-datastub-producer:0.3.6","-c","export NODE_IP=$(hostname -i); exec /app/datastub-producer")
 defer docker("rm","-f",pname);must(pargs...)
 cargs:=append([]string{"run","--pull=never","-d","--name",cname},common...);cargs=append(cargs,"-p","127.0.0.1::9511","-v",filepath.Join(fixture,"consumer.yaml")+":/app/config.yaml:ro","privreg.com:8443/huajuan6848/fdke-datastub-consumer:0.3.6")
 defer docker("rm","-f",cname);must(cargs...)
 defer func(){for name,component:=range map[string]string{pname:"producer",cname:"consumer"}{logs,_:=docker("logs",name);os.WriteFile(filepath.Join(*out,component+".log"),[]byte(logs),0644)};save(filepath.Join(*out,"events.json"),events.all());save(filepath.Join(*out,"source_ledger.json"),ledger.all());save(filepath.Join(*out,"registry_requests.json"),requests.all());save(filepath.Join(*out,"metadata.json"),map[string]interface{}{"started_utc":begun.UTC(),"duration_seconds":now(),"network":network,"containers":[]string{pname,cname},"source_boundary":"direct gRPC to Producer, not physical devices/Mapper/DMI","registry":"controlled HTTP simulator","app_order":apps,"limits":"each container 0.5 CPU, 256MiB, 128 pids","producer_image":must("image","inspect","privreg.com:8443/huajuan6848/fdke-datastub-producer:0.3.6","--format","{{.Id}}"),"consumer_image":must("image","inspect","privreg.com:8443/huajuan6848/fdke-datastub-consumer:0.3.6","--format","{{.Id}}")})}()
 socket:=filepath.Join(fixture,"socket","datastub","ds.sock");deadline:=time.Now().Add(15*time.Second);for{if _,e=os.Stat(socket);e==nil{break};if time.Now().After(deadline){panic("producer socket startup timeout")};time.Sleep(100*time.Millisecond)}
 cwd,_:=os.Getwd();dialSocket,err:=filepath.Rel(cwd,socket);if err!=nil{panic(err)};if len(dialSocket)>100{panic("run from experiment directory to keep Unix socket dial path short")};conn,e:=grpc.Dial("passthrough:///fixture",grpc.WithInsecure(),grpc.WithContextDialer(func(ctx context.Context,_ string)(net.Conn,error){return (&net.Dialer{}).DialContext(ctx,"unix",dialSocket)}));if e!=nil{panic(e)};defer conn.Close();client:=pb.NewDataStubServiceClient(conn)
 seq:=0;push:=func(device string){seq++;p:=map[string]interface{}{"sequence":seq,"white":seq*10,"black":seq*100};raw:=map[string]interface{}{"sequence":seq,"raw_value":device};payload,_:=json.Marshal(map[string]interface{}{"parsed":map[string]interface{}{"device_msg":p,"device_time":"2026-11-29 00:00:00.000"},"raw":raw});sendStarted:=now();ctx,cancel:=context.WithTimeout(context.Background(),time.Second);defer cancel();_,err:=client.PushDeviceEvent(ctx,&pb.PushDeviceEventRequest{Device:&pb.Device{Name:device},Event:&pb.DeviceEvent{Name:"tick",Payload:payload}});row:=map[string]interface{}{"send_started":sendStarted,"elapsed":now(),"phase":phase.Load(),"device_name":device,"device_topic":"event_tick","parsed":p,"raw":raw,"rpc_ok":err==nil};if err!=nil{row["error"]=err.Error()};ledger.add(row)}
 push("d0");push("d1");for _,r:=range ledger.all(){if r["rpc_ok"]==false{panic(fmt.Sprintf("source startup failed: %v",r["error"]))}};deadline=time.Now().Add(3*time.Second);for{_,a:=reg.Load("d0/event_tick");_,b:=reg.Load("d1/event_tick");if a&&b{break};if time.Now().After(deadline){panic("source registry startup timeout")};time.Sleep(50*time.Millisecond)};time.Sleep(300*time.Millisecond)
 wsURL:="ws://"+must("port",cname,"9511/tcp")+"/subscribe?app_id="
 var wg sync.WaitGroup;var sessions []*websocket.Conn
 open:=func(app,session string){var ws *websocket.Conn;deadline:=time.Now().Add(5*time.Second);for{ws,_,e=websocket.DefaultDialer.Dial(wsURL+app,nil);if e==nil{break};if time.Now().After(deadline){panic(e)};time.Sleep(100*time.Millisecond)};sessions=append(sessions,ws);events.add(map[string]interface{}{"elapsed":now(),"phase":phase.Load(),"session":session,"app_id":app,"kind":"opened","mode_at_open":mode(app),"fields_at_open":fields(app)});wg.Add(1);go func(){defer wg.Done();for{var msg map[string]interface{};if err:=ws.ReadJSON(&msg);err!=nil{events.add(map[string]interface{}{"elapsed":now(),"phase":phase.Load(),"session":session,"app_id":app,"kind":"read_end","detail":err.Error()});return};events.add(map[string]interface{}{"elapsed":now(),"phase":phase.Load(),"session":session,"app_id":app,"kind":"snapshot","message":msg})}}()}
 stage("connected_idle");for _,a:=range apps{open(a,a+"-epoch0")};time.Sleep(400*time.Millisecond)
 sendFor:=func(duration,interval time.Duration){end:=time.Now().Add(duration);for time.Now().Before(end){push("d0");time.Sleep(interval)}}
 stage("normal");sendFor(2*time.Second,50*time.Millisecond)
 stage("silent");time.Sleep(time.Second)
 stage("merge");sendFor(time.Second,10*time.Millisecond)
 stage("config_transition");changed.Store(true);sendFor(6*time.Second,100*time.Millisecond)
 stage("old_connection");sendFor(time.Second,50*time.Millisecond)
 stage("reconnected");open("cf","cf-epoch1");sendFor(time.Second,50*time.Millisecond)
 stage("registry503");outage.Store(true);sendFor(6*time.Second,50*time.Millisecond);outage.Store(false)
 stage("recovery");sendFor(time.Second,50*time.Millisecond)
 stage("cleanup");for _,s:=range sessions{s.Close()};wg.Wait()
 fmt.Printf("captured %d events, %d source sends, %d registry requests in %.2fs\n",len(events.all()),len(ledger.all()),len(requests.all()),now())
}
