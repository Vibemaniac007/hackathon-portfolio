import com.hackathon.patientcompanion.PairingValues;
public class PairingValuesTest {
    public static void main(String[] args) throws Exception {
        String pin = new String(new char[64]).replace('\0','a');
        String key = new String(new char[43]).replace('\0','b');
        String[] result = PairingValues.validate("https://192.168.1.2:8765/", pin, key);
        if(!result[0].equals("https://192.168.1.2:8765"))throw new AssertionError();
        String[][] invalid = {
            {"http://192.168.1.2:8765",pin,key},
            {"https://8.8.8.8:8765",pin,key},
            {"https://192.168.1.2:8765/path",pin,key},
            {"https://192.168.1.2:8765", "abc",key},
            {"https://192.168.1.2:8765",pin,"short"},
            {"https://user:pass@192.168.1.2:8765",pin,key}
        };
        for(String[] value:invalid){
            boolean rejected=false;
            try{PairingValues.validate(value[0],value[1],value[2]);}catch(Exception e){rejected=true;}
            if(!rejected)throw new AssertionError("Invalid pairing accepted");
        }
        System.out.println("Pairing validation: valid input passed; 6 invalid cases rejected.");
    }
}
