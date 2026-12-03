package com.hackathon.patientcompanion;
import java.net.URL;
import java.util.Locale;

/** Validate a local pairing document before changing any UI fields. */
public final class PairingValues {
    private PairingValues() {}
    public static String[] validate(String address, String fingerprint, String token) throws Exception {
        String base=address.trim().replaceAll("/+$", "");
        URL url=new URL(base);
        String[] ip=url.getHost().split("\\.");
        boolean local=false;
        if(ip.length==4){
            int a=Integer.parseInt(ip[0]), b=Integer.parseInt(ip[1]);
            local=a==10 || (a==192 && b==168) || (a==172 && b>=16 && b<=31);
            for(String part:ip)if(!part.matches("[0-9]{1,3}") || Integer.parseInt(part)>255)local=false;
        }
        if(!url.getProtocol().equals("https") || !local || !url.getPath().isEmpty() || url.getQuery()!=null || url.getUserInfo()!=null || url.getRef()!=null)
            throw new IllegalArgumentException("Expected the Mac's private HTTPS address");
        String pin=fingerprint.replaceAll("[:\\s]", "").toLowerCase(Locale.ROOT);
        String key=token.trim();
        if(!pin.matches("[0-9a-f]{64}"))throw new IllegalArgumentException("Incomplete certificate fingerprint");
        if(!key.matches("[A-Za-z0-9_-]{32,128}"))throw new IllegalArgumentException("Invalid pairing token");
        return new String[]{base,pin,key};
    }
}
