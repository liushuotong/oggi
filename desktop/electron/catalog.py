from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from oggi.agents.tools.categories import catalog
from oggi.desktop.presets import template
data=dict(groups=catalog(),zh=template(lambda a,b:a),en=template(lambda a,b:b))
out=Path(__file__).resolve().parent/"build/catalog.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
