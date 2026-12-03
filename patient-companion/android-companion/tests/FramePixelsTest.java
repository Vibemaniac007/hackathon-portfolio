package com.hackathon.patientcompanion;
public class FramePixelsTest {
    static void check(boolean value){if(!value)throw new AssertionError();}
    static void bad(Runnable r){try{r.run();throw new AssertionError("Expected rejection");}catch(IllegalArgumentException expected){}}
    public static void main(String[] args){
        check(FramePixels.decode(new byte[]{10,20,30},1,1,3,2)[0]==0xff0a141e);
        check(FramePixels.decode(new byte[]{10,20,30},1,1,3,3)[0]==0xff1e140a);
        check(FramePixels.decode(new byte[]{(byte)255},1,1,1,1)[0]==0xffffffff);
        check(FramePixels.decode(new byte[]{10,20,30,0},1,1,4,4)[0]==0xff0a141e);
        check(FramePixels.decode(new byte[]{10,20,30,0},1,1,4,5)[0]==0xff1e140a);
        int[] padded=FramePixels.decode(new byte[]{1,2,3,99,4,5,6,99},1,2,4,2);
        check(padded[1]==0xff040506);
        check(FramePixels.stride(1,2,8,3,2,4)==4);
        bad(()->FramePixels.stride(1,2,6,3,2,4));
        bad(()->FramePixels.stride(1,2,8,1,2,4));
        bad(()->FramePixels.stride(4096,4096,16000000,1,1,0));
        bad(()->FramePixels.channels(0));
        bad(()->FramePixels.decode(new byte[2],1,1,3,2));
        System.out.println("FramePixels: 12 checks passed");
    }
}
