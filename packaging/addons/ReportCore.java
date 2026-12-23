package Plugin;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;

public class ReportCore {
    public static void process(Path input, Path output) throws IOException {
        String name = new PluginInject().getPluginName();
        boolean go = name.equals("Plant GO Slim");
        boolean busco = name.equals("BUSCO Review");
        Pattern pattern = Pattern.compile(go ? "\\bGO:[0-9]{7}\\b" : "\\bK[0-9]{5}\\b");
        Map<String,String> labels = new HashMap<>();
        if (go) {
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                    ReportCore.class.getResourceAsStream("/plant.tsv"),StandardCharsets.UTF_8))) {
                reader.readLine();
                String line;
                while ((line = reader.readLine()) != null) {
                    String[] parts = line.split("\\t");
                    String id = parts[0].substring(parts[0].lastIndexOf("GO_")).replace('_',':').replace(">","");
                    labels.put(id,parts[1].replace("\"",""));
                }
            }
        }
        Map<String,Set<String>> counts = new TreeMap<>();
        Map<String,String> statuses = new TreeMap<>();
        try (BufferedReader reader = Files.newBufferedReader(input)) {
            String line;
            while ((line=reader.readLine()) != null) {
                if (line.isBlank() || line.startsWith("#")) continue;
                String[] parts=line.split("\\t",2);
                if (parts.length<2 || parts[0].isBlank()) continue;
                if (busco) {
                    String status=parts[1].split("\\t")[0];
                    if (!List.of("Complete","Duplicated","Fragmented","Missing").contains(status)) continue;
                    String old=statuses.put(parts[0],status);
                    if (old!=null && !old.equals(status)) throw new IOException("Conflicting BUSCO status: "+parts[0]);
                    counts.computeIfAbsent(status,k->new HashSet<>()).add(parts[0]);
                } else {
                    Matcher m=pattern.matcher(parts[1]);
                    while (m.find()) counts.computeIfAbsent(m.group(),k->new HashSet<>()).add(parts[0]);
                }
            }
        }
        if (counts.isEmpty()) throw new IOException("Expected "+(busco?"BUSCO full_table.tsv":"TSV with ID in column 1 and "+(go?"GO":"KO")+" identifiers in subsequent columns"));
        try (BufferedWriter writer = Files.newBufferedWriter(output,StandardOpenOption.CREATE_NEW)) {
            writer.write(busco?"status\tunique_markers\tfraction\n":go?"GO\tunique_ids\tdirect_slim_label\n":"KO\tunique_ids\n");
            for (String id: counts.keySet()) {
                int n=counts.get(id).size();
                writer.write(id+"\t"+n+(busco?"\t"+(double)n/statuses.size():go?"\t"+labels.getOrDefault(id,"not_in_slim"):"")+"\n");
            }
        }
    }
}
