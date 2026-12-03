package com.hackathon.patientcompanion;

import android.app.Activity;
import android.Manifest;
import android.content.pm.PackageManager;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.graphics.*;
import android.os.Handler;
import android.os.Looper;
import android.util.Size;
import android.view.Surface;
import android.view.TextureView;
import java.io.ByteArrayOutputStream;
import java.util.*;

/** Public Android Camera2 only; no inferred vendor Binder calls or navigation camera controls. */
public final class RobotCamera implements TextureView.SurfaceTextureListener {
    public interface Listener { void status(String value); }
    private final Activity activity;
    private final TextureView preview;
    private final Listener listener;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private CameraDevice device;
    private CameraCaptureSession session;
    private Surface surface;
    private boolean running=false;
    private long lastFrame=0;
    private String pendingId=null;
    private int epoch=0, rotation=0;
    private Size size=new Size(1280,720);

    public RobotCamera(Activity owner, TextureView view, Listener sink) {
        activity=owner; preview=view; listener=sink; preview.setSurfaceTextureListener(this);
    }
    private CameraManager manager(){ return (CameraManager)activity.getSystemService(Activity.CAMERA_SERVICE); }
    public String[] ids() throws CameraAccessException { return manager().getCameraIdList(); }
    public String label(String id) {
        try {
            Integer facing=manager().getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING);
            return "Camera "+id+" • "+(facing!=null && facing==CameraCharacteristics.LENS_FACING_FRONT ? "front" : facing!=null && facing==CameraCharacteristics.LENS_FACING_EXTERNAL ? "external" : "back/other");
        } catch(Exception e){return "Camera "+id;}
    }
    public void start(String id) {
        stop();
        if(activity.checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){
            activity.requestPermissions(new String[]{Manifest.permission.CAMERA},42);
            listener.status("Allow camera permission, then tap Start camera again."); return;
        }
        pendingId=id;
        if(preview.isAvailable()) open(id);
        else listener.status("Waiting for preview surface…");
    }
    private void open(String id) {
        final int version=epoch;
        try {
            CameraCharacteristics info=manager().getCameraCharacteristics(id);
            StreamConfigurationMap map=info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Size[] sizes=map==null ? null : map.getOutputSizes(SurfaceTexture.class);
            if(sizes==null || sizes.length==0) throw new Exception("Camera has no standard preview stream");
            size=sizes[0];
            long best=Long.MAX_VALUE;
            for(Size candidate:sizes){
                if(candidate.getWidth()>1920 || candidate.getHeight()>1200)continue;
                long score=Math.abs((long)candidate.getWidth()*candidate.getHeight()-1280L*720);
                if(score<best){best=score;size=candidate;}
            }
            Integer orientation=info.get(CameraCharacteristics.SENSOR_ORIENTATION);
            Integer facing=info.get(CameraCharacteristics.LENS_FACING);
            int display=activity.getWindowManager().getDefaultDisplay().getRotation()*90;
            int sensor=orientation==null ? 0 : orientation;
            rotation=(sensor + (facing!=null && facing==CameraCharacteristics.LENS_FACING_FRONT ? display : -display)+360)%360;
            preview.getSurfaceTexture().setDefaultBufferSize(size.getWidth(),size.getHeight());
            transform();
            manager().openCamera(id,new CameraDevice.StateCallback(){
                @Override public void onOpened(CameraDevice camera){
                    if(version!=epoch){camera.close();return;} device=camera;
                    try {
                        surface=new Surface(preview.getSurfaceTexture());
                        camera.createCaptureSession(Collections.singletonList(surface),new CameraCaptureSession.StateCallback(){
                            @Override public void onConfigured(CameraCaptureSession ready){
                                if(version!=epoch){ready.close();return;} session=ready;
                                try {
                                    CaptureRequest.Builder request=camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                                    request.addTarget(surface); request.set(CaptureRequest.CONTROL_MODE,CaptureRequest.CONTROL_MODE_AUTO);
                                    ready.setRepeatingRequest(request.build(),null,ui); running=true;
                                    listener.status("Robot camera started: "+id+" • "+size.getWidth()+"x"+size.getHeight()+". Verify the intended view.");
                                    ui.postDelayed(() -> {if(version==epoch && lastFrame==0)listener.status("Camera opened but no frames arrived. Close other camera apps or ask the team about camera access.");},5000);
                                }catch(Exception e){error(e);}
                            }
                            @Override public void onConfigureFailed(CameraCaptureSession s){if(version==epoch)error(new Exception("Preview configuration failed"));}
                        },ui);
                    }catch(Exception e){error(e);}
                }
                @Override public void onDisconnected(CameraDevice camera){camera.close(); if(version==epoch)error(new Exception("Camera disconnected"));}
                @Override public void onError(CameraDevice camera,int code){camera.close();if(version==epoch)error(new Exception("Camera error "+code+"; another app may own it"));}
            },ui);
        }catch(Exception e){error(e);}
    }
    private void error(Exception e){stop();listener.status(e.getMessage()==null ? "Camera unavailable" : e.getMessage());}
    public boolean fresh(){return running && lastFrame>0 && android.os.SystemClock.elapsedRealtime()-lastFrame<1000;}
    public byte[] capture() throws Exception {
        if(!fresh())throw new Exception("Start the camera and wait for a live preview first");
        float factor=Math.min(1f,1280f/Math.max(size.getWidth(),size.getHeight()));
        Bitmap bitmap=preview.getBitmap(Math.max(1,Math.round(size.getWidth()*factor)),Math.max(1,Math.round(size.getHeight()*factor)));
        if(bitmap==null)throw new Exception("Could not capture the preview");
        if(rotation!=0){Matrix matrix=new Matrix();matrix.postRotate(rotation); Bitmap turned=Bitmap.createBitmap(bitmap,0,0,bitmap.getWidth(),bitmap.getHeight(),matrix,true);if(turned!=bitmap){bitmap.recycle();bitmap=turned;}}
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        bitmap.compress(Bitmap.CompressFormat.JPEG,90,bytes);bitmap.recycle();
        if(bytes.size()>2*1024*1024)throw new Exception("Captured JPEG too large");
        return bytes.toByteArray();
    }
    private void transform(){
        if(preview.getWidth()==0 || preview.getHeight()==0)return;
        Matrix matrix=new Matrix();
        float cx=preview.getWidth()/2f,cy=preview.getHeight()/2f;
        if(rotation==90 || rotation==270){matrix.postScale(preview.getHeight()/(float)preview.getWidth(),preview.getWidth()/(float)preview.getHeight(),cx,cy);}
        matrix.postRotate(rotation,cx,cy);preview.setTransform(matrix);
    }
    public void stop(){epoch++;running=false;lastFrame=0;pendingId=null;
        if(session!=null){session.close();session=null;} if(device!=null){device.close();device=null;} if(surface!=null){surface.release();surface=null;}
    }
    @Override public void onSurfaceTextureAvailable(SurfaceTexture s,int w,int h){if(pendingId!=null)open(pendingId);}
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture s,int w,int h){transform();}
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture s){stop();return true;}
    @Override public void onSurfaceTextureUpdated(SurfaceTexture s){lastFrame=android.os.SystemClock.elapsedRealtime();}
}
