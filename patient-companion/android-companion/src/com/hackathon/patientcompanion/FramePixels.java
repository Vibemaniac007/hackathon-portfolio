package com.hackathon.patientcompanion;

/** Explicit operator-selected layout; never infer color order from elementSize. */
public final class FramePixels {
    public static int channels(int format) {
        if(format==1)return 1;
        if(format==2 || format==3)return 3;
        if(format==4 || format==5)return 4;
        throw new IllegalArgumentException("Select the organizer-confirmed pixel format");
    }
    public static int stride(int w,int h,int size,int element,int format,int requested) {
        int c=channels(format);
        if(w<=0 || h<=0 || w>4096 || h>4096 || (long)w*h>4000000 || element!=c)
            throw new IllegalArgumentException("Unsupported dimensions or element size");
        int stride=requested==0?w*c:requested;
        if(stride<w*c || size<=0 || size>16000000 || (long)stride*h>size)
            throw new IllegalArgumentException("Invalid stride or buffer length");
        return stride;
    }
    public static int[] decode(byte[] bytes,int w,int h,int stride,int format) {
        int c=channels(format);
        if(w<=0 || h<=0 || (long)w*h>4000000 || stride<(long)w*c || (long)stride*h>bytes.length)
            throw new IllegalArgumentException("Invalid pixel buffer");
        int[] out=new int[w*h];
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            int o=y*stride+x*c, r=bytes[o]&255,g=r,b=r;
            if(c>1){g=bytes[o+1]&255;b=bytes[o+2]&255;if(format==3 || format==5){int t=r;r=b;b=t;}}
            out[y*w+x]=0xff000000|(r<<16)|(g<<8)|b;
        }
        return out;
    }
}
