package lab.offline.integrity;

import android.app.Application;
import android.os.SystemClock;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import org.dsh.testing.DshNetwork;
import org.dsh.testing.DshProvider;
import org.dsh.testing.DshState;
import org.json.*;

/** The only writable state is the volatile experiment counter and the two test switches. */
public final class LabApp extends Application {
    private static final String ROUTE="http://127.0.0.1:18765/probe";
    private final DshState runtime=new DshState("runtime"), points=new DshState("instrumentation");
    private final DshNetwork network=new DshNetwork(ROUTE);
    private final AtomicInteger count=new AtomicInteger(3);
    private final AtomicBoolean renderPoint=new AtomicBoolean(), requestPoint=new AtomicBoolean();
    private final AtomicBoolean running=new AtomicBoolean();
    private volatile String result="尚未发起请求";
    private volatile JSONObject current=new JSONObject();
    Jury jury;
    int count(){return count.get();}
    boolean pointOn(){return renderPoint.get();}

    private DshState.Field toggle(AtomicBoolean enabled){
        return new DshState.Field(){
            public Object get(){return enabled.get();}
            public void set(Object value){enabled.set((Boolean)value);}
        };
    }
    @Override public void onCreate(){
        super.onCreate();
        runtime.add("lab.count",new DshState.Field(){
            public Object get(){return count.get();}
            public void set(Object value) throws JSONException {
                double n=((Number)value).doubleValue();
                if(n<0 || n>100 || n!=Math.floor(n)) throw new IllegalArgumentException();
                count.set((int)n);
                runtime.event("lab.count",new JSONObject().put("count",(int)n));
            }
        });
        runtime.add("lab.result",()->result);
        runtime.add("lab.running",running::get);
        for(String field:new String[]{"hp","energy","gold","stage","seq","page","enemy","linked","blocked"})
            runtime.add("voyage."+field,()->current.opt(field));
        points.add("voyage.render",toggle(renderPoint));
        points.add("lab.request",toggle(requestPoint));
        jury=new Jury(this);
        DshProvider.register("runtime",jury.watch("runtime",runtime));
        DshProvider.register("instrumentation",jury.watch("instrumentation",points));
        DshProvider.register("network",jury.watch("network",network));
    }
    void publish(Voyage v,int page,boolean blocked){
        try {
            JSONObject next=new JSONObject().put("hp",v.hp).put("energy",v.energy).put("gold",v.gold)
                .put("stage",v.stage).put("seq",v.seq).put("page",page).put("enemy",v.enemy)
                .put("linked",v.linked()).put("blocked",blocked);
            JSONObject previous=current;
            current=next;
            // Event seq belongs to the SDK. Preserve the application's sequence under a separate key.
            JSONObject event=new JSONObject().put("snapshot",next);
            if(!previous.toString().equals(next.toString())) runtime.event("voyage.state",event);
            if(renderPoint.get()){points.event("voyage.render",event);jury.renderPoint();}
        } catch(JSONException impossible){throw new IllegalStateException(impossible);}
    }
    String summary(){return "lab.count = "+count.get()+"    ·    "+(running.get()?"正在请求…":result);}
    boolean testing(){return running.get();}
    void probe(int sample,Runnable onComplete){
        if(!running.compareAndSet(false,true)) return;
        int ticket=jury.ticket();
        new Thread(()->{
            String trace=UUID.randomUUID().toString().replace("-","");
            long start=SystemClock.elapsedRealtime();
            int quantity=count.get();
            String outcome;
            try {
                JSONObject body=new JSONObject().put("count",quantity);
                DshNetwork.Result response=network.execute("POST",ROUTE,trace,body,()->send(sample,body));
                outcome="HTTP "+response.status+(response.body.has("count")?" · 回显 "+response.body.optInt("count"):" · 无回显");
            } catch(SocketTimeoutException timeout){outcome="读取超时";}
            catch(BindException bind){outcome="回环端口被占用";}
            catch(IOException error){outcome="DSH offline simulation".equals(error.getMessage())?"模拟离线":"传输失败";}
            catch(JSONException error){outcome="样本编码失败";}
            long duration=SystemClock.elapsedRealtime()-start;
            result=outcome+" · "+duration+" ms\nTrace "+trace;
            jury.network(ticket,sample,outcome,trace);
            try {
                JSONObject event=new JSONObject().put("traceId",trace).put("durationMs",duration)
                    .put("sample",sample).put("count",quantity).put("outcome",outcome);
                runtime.event("lab.request",event);
                if(requestPoint.get()) points.event("lab.request",event);
            } catch(JSONException impossible){throw new IllegalStateException(impossible);}
            finally {running.set(false);onComplete.run();}
        },"lab-network").start();
    }

    // One request per listener. No device-external bind, no game payload and no persistent service.
    private static DshNetwork.Result send(int sample,JSONObject request) throws IOException {
        byte[] data=request.toString().getBytes(StandardCharsets.UTF_8);
        try(ServerSocket server=new ServerSocket()){
            server.setReuseAddress(true);
            server.bind(new InetSocketAddress("127.0.0.1",18765),1);
            server.setSoTimeout(1500);
            new Thread(()->serve(server,sample,data),"lab-loopback").start();
            HttpURLConnection c=(HttpURLConnection)new URL(ROUTE).openConnection(Proxy.NO_PROXY);
            try {
                c.setInstanceFollowRedirects(false); c.setUseCaches(false);
                c.setConnectTimeout(1000); c.setReadTimeout(sample==0?350:1500);
                c.setRequestMethod("POST"); c.setDoOutput(true); c.setFixedLengthStreamingMode(data.length);
                c.setRequestProperty("Content-Type","application/json");
                c.setRequestProperty("Connection","close");
                try(OutputStream out=c.getOutputStream()){out.write(data);}
                int code=c.getResponseCode();
                try(InputStream in=code>=400?c.getErrorStream():c.getInputStream()){
                    if(in==null) throw new IOException();
                    ByteArrayOutputStream bytes=new ByteArrayOutputStream();
                    int b;
                    while((b=in.read())!=-1){if(bytes.size()>=256) throw new IOException();bytes.write(b);}
                    return new DshNetwork.Result(code,new JSONObject(bytes.toString("UTF-8")),bytes.size());
                } catch(JSONException invalid){throw new IOException(invalid);}
            } finally {c.disconnect();}
        }
    }
    private static void serve(ServerSocket server,int sample,byte[] expected){
        try(Socket peer=server.accept()){
            peer.setSoTimeout(1200);
            InputStream in=new BufferedInputStream(peer.getInputStream());
            int trailer=0;
            for(int n=0;n<4096 && trailer!=0x0d0a0d0a;n++){
                int b=in.read(); if(b<0) return;
                trailer=(trailer<<8)|b;
            }
            if(trailer!=0x0d0a0d0a) return;
            for(byte b:expected) if(in.read()!=(b&255)) return;
            if(sample==0){in.read();return;} // Withhold reply until client timeout, bounded by peer timeout.
            OutputStream out=peer.getOutputStream();
            String status=sample==503?"503 Service Unavailable":"200 OK";
            out.write(("HTTP/1.1 "+status+"\r\nContent-Type: application/json\r\nContent-Length: "+expected.length+
                "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            out.write(expected);out.flush();
        } catch(IOException ignored){/* The client reports bind, disconnect or timeout. */}
    }
}
