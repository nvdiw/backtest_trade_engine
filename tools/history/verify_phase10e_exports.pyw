"""Read-only workbook semantic audit, streaming large worksheets."""
import gzip,hashlib,json,sys,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
NS={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

def audit(record):
    path=Path(record['workbook']);sheets=[]
    with zipfile.ZipFile(path) as archive:
        styles=ET.fromstring(archive.read('xl/styles.xml'))
        custom={int(e.attrib['numFmtId']):e.attrib['formatCode'] for e in styles.findall('m:numFmts/m:numFmt',NS)}
        formats=[custom.get(int(e.attrib['numFmtId']),str(e.attrib['numFmtId'])) for e in styles.find('m:cellXfs',NS)]
        from openpyxl import load_workbook
        book=load_workbook(path,read_only=True);names=book.sheetnames;book.close()
        for index,name in enumerate(names,1):
            digest=hashlib.sha256();cell_count=0;rows=0;conditional=[];freeze=None;filters=[];formulas=0;excluded=set()
            with archive.open(f'xl/worksheets/sheet{index}.xml') as handle:
                for _,element in ET.iterparse(handle,events=('end',)):
                    tag=element.tag.rsplit('}',1)[-1]
                    if tag=='row':
                        rows+=1
                        cells=list(element)
                        labels=[''.join(c.itertext()) for c in cells]
                        if name=='Executive Summary' and any('Snapshot export time UTC' in label for label in labels):
                            excluded.add('B'+element.attrib['r'])
                        for cell in cells:
                            address=cell.attrib['r'];cell_count+=1
                            if name=='Dashboard' and address=='C65' or address in excluded:continue
                            values=[(child.tag.rsplit('}',1)[-1],''.join(child.itertext())) for child in cell]
                            formulas+=any(key=='f' for key,_ in values)
                            payload=[address,cell.attrib.get('t','n'),formats[int(cell.attrib.get('s',0))],values]
                            digest.update(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())
                        element.clear()
                    elif tag=='conditionalFormatting':conditional.append(element.attrib.get('sqref'))
                    elif tag=='pane':freeze=element.attrib.get('topLeftCell')
                    elif tag=='autoFilter':filters.append(element.attrib.get('ref'))
            sheets.append(dict(sheet=name,rows=rows,cells=cell_count,semantic_hash=digest.hexdigest(),
                conditional_ranges=conditional,freeze=freeze,filters=filters,formulas=formulas))
        charts={n:hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist() if n.startswith('xl/charts/chart') and n.endswith('.xml')}
        tables={n:hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist() if n.startswith('xl/tables/table') and n.endswith('.xml')}
        assert archive.testzip() is None
    export=Path(record['output'])/'candidates.csv.gz'
    with gzip.open(export,'rb') as handle:csv=hashlib.file_digest(handle,'sha256').hexdigest()
    return dict(sheets=sheets,charts=charts,tables=tables,lossless_csv_hash=csv,
        analysis_csv_hashes=record['csv_hashes'],style_count=len(formats))

if __name__=='__main__':
    out=ROOT/'outputs/phase10e';result={}
    for workload in ['ma','pulse','archive']:
        before=json.loads((out/f'final_{workload}_before_1.json').read_text())
        after=json.loads((out/f'final_{workload}_after_1.json').read_text())
        a=audit(before);b=audit(after)
        result[workload]=dict(before=a,after=b,equal=a==b,
            mismatch_sections=[key for key in a if a[key]!=b[key]])
        print(workload,result[workload]['mismatch_sections'],flush=True)
    (out/'semantic_parity.json').write_text(json.dumps(result,indent=2))
    if not all(row['equal'] for row in result.values()):sys.exit(1)
