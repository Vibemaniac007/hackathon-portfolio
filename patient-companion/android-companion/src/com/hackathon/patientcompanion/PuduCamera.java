package com.hackathon.patientcompanion;

import android.app.Activity;
import android.content.*;
import android.os.*;
import android.graphics.Bitmap;
import android.widget.ImageView;
import com.pudutech.peanut.tp.ITpRobotGatewayService;
import com.pudutech.peanut.tp.camera.ITpCameraMarkerFrameCallback;
import com.pudutech.peanut.tp.camera.ITpCameraPalletFrameCallback;
import java.io.*;
import android.system.Os;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

/** Organizer-supplied AIDL. Front/Mono control, plus listen-only tray capture and diagnostic. */
public final class PuduCamera {
    public interface Listener { void status(String message); }
    private final Activity activity;
    private final ImageView preview;
    private final Listener listener;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final ExecutorService control=Executors.newSingleThreadExecutor();
    private final ExecutorService pixels=Executors.newSingleThreadExecutor();
    private final AtomicBoolean processing=new AtomicBoolean();
    private final String name="patient-companion-"+java.util.UUID.randomUUID();
    private volatile int epoch=0;
    private volatile long updated=0, lastCallback=0;
    private volatile byte[] jpeg;
    private volatile boolean active=false;
    private ServiceConnection connection;
    private boolean bound=false;
    // Only accessed on the serial control executor.
    private ITpRobotGatewayService gateway;
    private boolean registered=false, started=false, trayRegistered=false;
    private volatile String trace="";
    private volatile int callbacks=0;
    private volatile String label="front";
    private interface Connected{void run(ITpRobotGatewayService g) throws Exception;}
    private Bitmap displayed;
    private final Runnable freshness = new Runnable(){public void run(){
        if(active && updated>0 && SystemClock.elapsedRealtime()-updated>=1000){
            jpeg=null;updated=0;preview.setImageDrawable(null);
            if(displayed!=null){displayed.recycle();displayed=null;}
            listener.status("Camera frames stale. Recognition disabled until fresh frames arrive.");
        }
        ui.postDelayed(this,500);
    }};
    public PuduCamera(Activity a,ImageView p,Listener l){activity=a;preview=p;listener=l;ui.post(freshness);}
    private void report(int e,String message){ui.post(()->{if(e==epoch)listener.status(message);});}
    /** Keep every completed step visible so a timeout shows how far the service got. */
    private void step(int e,String message){if(e!=epoch)return;trace=trace.isEmpty()?message:trace+"\n"+message;report(e,trace);}
    public boolean fresh(){return active && jpeg!=null && SystemClock.elapsedRealtime()-updated<1000;}
    public byte[] capture(){if(!fresh())throw new IllegalStateException("No fresh decoded PUDU camera frame");return jpeg.clone();}

    public void start(int format,int requestedStride,boolean startFirst){
        stop(); final int e=epoch; active=true; trace=""; callbacks=0; label="front";
        listener.status("Binding to PUDU front-camera service…");
        ITpCameraMarkerFrameCallback callback=new ITpCameraMarkerFrameCallback.Stub(){
            public void onFrame(ParcelFileDescriptor fd,int rows,int cols,int size,int element,long vendorTime){
                if(e==epoch && ++callbacks==1)step(e,"5. First front frame: "+cols+"x"+rows+", bytes="+size+", element="+element);
                handle(e,fd,rows,cols,size,element,format,requestedStride);
            }
        };
        bind(e,g->{
            if(startFirst){
                started=true;g.runMonocularCamera();step(e,"3. runMonocularCamera returned");
                registered=true;g.addMonoCameraListener(name,callback);step(e,"4. addMonoCameraListener returned");
            }else{
                registered=true;g.addMonoCameraListener(name,callback);step(e,"3. addMonoCameraListener returned");
                started=true;g.runMonocularCamera();step(e,"4. runMonocularCamera returned");
            }
            step(e,"Waiting up to 30 s for front frames…");
        });
        ui.postDelayed(()->{if(e==epoch && callbacks==0)stopWith(trace+"\nNo front frames in 30 s. Try the other start order, or run the tray test.");},30000);
    }

    /** Listen-only tray feed (on after self-test); frames from the chosen location go through the same decoder. */
    public void startTray(int location,int format,int requestedStride){
        stop(); final int e=epoch; active=true; trace=""; callbacks=0; label="tray "+(location+1);
        listener.status("Binding to PUDU service for tray "+(location+1)+"…");
        ITpCameraPalletFrameCallback callback=new ITpCameraPalletFrameCallback.Stub(){
            public void onFrame(int where,ParcelFileDescriptor fd,int rows,int cols,int size,int element,long time){
                if(e!=epoch || where!=location){try{if(fd!=null)fd.close();}catch(IOException ignored){}return;}
                if(++callbacks==1)step(e,"4. First tray "+(location+1)+" frame: "+cols+"x"+rows+", bytes="+size+", element="+element);
                handle(e,fd,rows,cols,size,element,format,requestedStride);
            }
        };
        bind(e,g->{trayRegistered=true;g.addPalletCameraListener(name+"-tray",callback);step(e,"3. addPalletCameraListener returned; waiting up to 15 s…");});
        ui.postDelayed(()->{if(e==epoch && callbacks==0)stopWith(trace+"\nNo frames from tray "+(location+1)+" in 15 s. Try the other tray.");},15000);
    }

    /** Copy one vendor frame (closing its descriptor on every path) and queue it for decoding. */
    private void handle(int e,ParcelFileDescriptor fd,int rows,int cols,int size,int element,int format,int requestedStride){
        long received=SystemClock.elapsedRealtime();
        if(fd==null){report(e,"Callback received without frame descriptor");return;}
        boolean acquired=false;
        try(ParcelFileDescriptor.AutoCloseInputStream input=new ParcelFileDescriptor.AutoCloseInputStream(fd)){
            if(e!=epoch || !active || received-lastCallback<250)return;
            lastCallback=received;
            if(format==0){report(e,trace+"\nFrames received: "+callbacks+". Select format/stride, then Start again.");return;}
            if(!processing.compareAndSet(false,true))return;
            acquired=true;
            int stride=FramePixels.stride(cols,rows,size,element,format,requestedStride);
            int needed=stride*rows;
            // The vendor descriptor must expose seekable/shared-memory bytes.
            byte[] copy=new byte[needed];
            int offset=0;
            while(offset<needed){
                int count=Os.pread(fd.getFileDescriptor(),copy,offset,needed-offset,offset);
                if(count<=0)throw new IOException("Short frame buffer");
                offset+=count;
            }
            pixels.execute(()->decode(e,copy,cols,rows,stride,format,received));
            acquired=false;
        }catch(Exception ex){report(e,"Frame layout/read failed: "+ex.getMessage());}
        finally{if(acquired)processing.set(false);}
    }

    /** Listen-only: the tray feed is on after self-test, so frames here prove the interface works. */
    public void testTray(){
        stop(); final int e=epoch; active=true; trace=""; callbacks=0;
        listener.status("Binding to PUDU service for tray test…");
        ITpCameraPalletFrameCallback callback=new ITpCameraPalletFrameCallback.Stub(){
            public void onFrame(int location,ParcelFileDescriptor fd,int rows,int cols,int size,int element,long time){
                try{if(fd!=null)fd.close();}catch(IOException ignored){}
                if(e!=epoch)return;
                if(++callbacks==1)step(e,"4. First tray frame: location "+location+", "+cols+"x"+rows+", bytes="+size+", element="+element);
            }
        };
        bind(e,g->{trayRegistered=true;g.addPalletCameraListener(name+"-tray",callback);step(e,"3. addPalletCameraListener returned; listening 15 s…");});
        ui.postDelayed(()->{if(e==epoch)stopWith(trace+(callbacks>0
            ? "\nTray OK: "+callbacks+" frames. The interface works; the front camera is not starting for this app."
            : "\nNo tray frames either. The service is not delivering to this app; ask organizer to check robot software."));},15000);
    }

    private void bind(int e,Connected then){
        connection=new ServiceConnection(){
            public void onServiceConnected(ComponentName n,IBinder binder){
                if(e!=epoch)return;
                step(e,"2. Service connected");
                control.execute(()->{
                    if(e!=epoch)return;
                    gateway=ITpRobotGatewayService.Stub.asInterface(binder);
                    try{then.run(gateway);}
                    catch(Exception ex){ui.post(()->{if(e==epoch)stopWith(trace+"\nPUDU call failed: "+ex);});}
                });
            }
            public void onServiceDisconnected(ComponentName n){if(e==epoch)stopWith(trace+"\nPUDU disconnected. Press Start to reconnect.");}
            public void onNullBinding(ComponentName n){if(e==epoch)stopWith(trace+"\nPUDU returned a null binding (service refused this app).");}
            public void onBindingDied(ComponentName n){if(e==epoch)stopWith(trace+"\nPUDU binding died. Press Start to reconnect.");}
        };
        try{
            bound=activity.bindService(new Intent().setComponent(new ComponentName("com.pudutech.robot.peanut","com.pudutech.peanut.robot_ui.thirdparty.TpRobotGatewayAidlService")),connection,Context.BIND_AUTO_CREATE);
            if(!bound){stopWith("1. Bind rejected: PUDU service unavailable or app not approved. Ask organizer to check robot software.");return;}
            step(e,"1. Bind accepted");
            ui.postDelayed(()->{if(e==epoch && gateway==null && trace.equals("1. Bind accepted"))stopWith(trace+"\nService never connected within 10 s.");},10000);
        }catch(Exception ex){stopWith("Cannot bind PUDU service: "+ex.getMessage());}
    }
    private void decode(int e,byte[] bytes,int w,int h,int stride,int format,long received){
        Bitmap bitmap=null;
        try{
            if(e!=epoch)return;
            bitmap=Bitmap.createBitmap(FramePixels.decode(bytes,w,h,stride,format),w,h,Bitmap.Config.ARGB_8888);
            if(Math.max(w,h)>1280){float scale=1280f/Math.max(w,h);Bitmap small=Bitmap.createScaledBitmap(bitmap,Math.round(w*scale),Math.round(h*scale),true);bitmap.recycle();bitmap=small;}
            ByteArrayOutputStream out=new ByteArrayOutputStream();bitmap.compress(Bitmap.CompressFormat.JPEG,90,out);
            byte[] result=out.toByteArray();if(result.length>2*1024*1024)throw new IOException("JPEG exceeds 2 MiB");
            final Bitmap ready=bitmap;bitmap=null;
            ui.post(()->{
                try{
                    if(e!=epoch || !active || SystemClock.elapsedRealtime()-received>=1000){ready.recycle();return;}
                    jpeg=result;updated=received;
                    preview.setImageBitmap(ready);if(displayed!=null)displayed.recycle();displayed=ready;
                    listener.status("Live PUDU "+label+" frame: "+w+"x"+h+". Verify orientation and colors before recognition.");
                }finally{processing.set(false);}
            });
        }catch(Exception ex){report(e,"Decode failed: "+ex.getMessage());processing.set(false);}
        finally{if(bitmap!=null)bitmap.recycle();if(e!=epoch)processing.set(false);}
    }
    private void stopWith(String message){stop();listener.status(message);}
    public void stop(){
        active=false;epoch++;jpeg=null;updated=0;lastCallback=0;
        preview.setImageDrawable(null);if(displayed!=null){displayed.recycle();displayed=null;}
        ServiceConnection old=connection;boolean wasBound=bound;connection=null;bound=false;
        control.execute(()->{
            String errors="";
            if(gateway!=null){
                try{if(started)gateway.stopMonocularCamera();}catch(Exception ex){errors=" Stop failed; organizer should verify camera stopped.";}
                try{if(registered)gateway.removeMonoCameraListener(name);}catch(Exception ex){errors+=" Listener cleanup failed.";}
                try{if(trayRegistered)gateway.removePalletCameraListener(name+"-tray");}catch(Exception ex){errors+=" Tray listener cleanup failed.";}
            }
            gateway=null;started=false;registered=false;trayRegistered=false;
            if(wasBound)try{activity.unbindService(old);}catch(Exception ignored){}
            if(!errors.isEmpty()){final String message=errors;ui.post(()->listener.status(message));}
        });
    }
    public void close(){ui.removeCallbacks(freshness);stop();control.shutdown();pixels.shutdown();}
}
