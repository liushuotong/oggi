"""Build small opt-in TBtools packages using a JDK 11+ and the GO Consortium plant term list."""
from pathlib import Path
import subprocess,zipfile,tempfile,sys
root=Path(__file__).resolve().parent
out=root.parents[1]/"dist/plugins"
out.mkdir(parents=True,exist_ok=True)
for name in ("Plant GO Slim","KEGG KO Counts","BUSCO Review"):
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp)
        src=d/"PluginInject.java"
        src.write_text('''package Plugin;
public class PluginInject {
    public String getPluginName(){return "'''+name+'''";}
    public javax.swing.JPanel generatePanel(){
        javax.swing.JPanel p=new javax.swing.JPanel();
        p.add(new javax.swing.JLabel(getPluginName()+" - use the headless workflow runner"));
        return p;
    }
}''')
        subprocess.run(["javac","--release","11","-d",d,src,root/"ReportCore.java"],check=True)
        jar=d/"Report.jar"
        with zipfile.ZipFile(jar,"w",zipfile.ZIP_DEFLATED) as z:
            for f in (d/"Plugin").glob("*.class"):z.write(f,"Plugin/"+f.name)
            if name=="Plant GO Slim":
                z.write(sys.argv[1],"plant.tsv")
                z.writestr("SOURCE.txt","TAIR Plant GO Slim, Gene Ontology Consortium, CC BY 4.0, https://current.geneontology.org/ontology/subsets/goslim_plant.tsv\nExact IDs only. No parent propagation.")
        with zipfile.ZipFile(out/(name+".plugin"),"w",zipfile.ZIP_DEFLATED) as z:
            z.write(jar,name+"/Report.jar")
            z.writestr(name+"/MenuConfig.ini","Reports\n")
