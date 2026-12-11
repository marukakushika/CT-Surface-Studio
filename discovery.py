import re,json
from pathlib import Path
import numpy as np
import tifffile

def natural(p):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)',str(p))]

def discover(folder):
    result=[]; groups={}; used=set()
    files=[p for p in Path(folder).rglob('*') if p.is_file()]
    for p in files:
        if p.suffix.lower()=='.mhd':
            try:
                d=dict(tuple(x.strip() for x in l.split('=',1)) for l in p.read_text().splitlines() if '=' in l)
                if d.get('CompressedData','False').lower()=='true' or int(d.get('HeaderSize','0'))!=0 or int(d.get('ElementNumberOfChannels','1'))!=1: continue
                if d.get('BinaryData','True').lower()!='true':continue
                if d.get('TransformMatrix','1 0 0 0 1 0 0 0 1').split()!=['1','0','0','0','1','0','0','0','1']:continue
                raw=p.parent/d['ElementDataFile']; dt={'MET_UCHAR':'u1','MET_CHAR':'i1','MET_USHORT':'u2','MET_SHORT':'i2','MET_FLOAT':'f4','MET_DOUBLE':'f8','MET_UINT':'u4','MET_INT':'i4'}[d['ElementType']]; dt=('>' if d.get('BinaryDataByteOrderMSB',d.get('ElementByteOrderMSB','False')).lower()=='true' else '<')+dt
                if raw.is_file():
                    result.append(dict(label=str(p),path=str(raw),shape_xyz=list(map(int,d['DimSize'].split())),spacing_xyz_mm=list(map(float,d.get('ElementSpacing','1 1 1').split())),dtype=dt));used.add(raw)
            except Exception:pass
    for p in files:
        if p in used:continue
        if p.suffix.lower()=='.raw':
            d={}; side=Path(str(p)+'.json')
            if side.exists():
                try:d=json.loads(side.read_text())
                except Exception:pass
            result.append(dict(d,label=str(p),path=str(p)))
        elif p.suffix.lower() in ('.tif','.tiff'):
            try:
                with tifffile.TiffFile(p) as t:
                    s=t.series[0]; shape=s.shape
                    if len(shape)==3 and s.axes[-2:]=='YX':result.append(dict(label=str(p),path=str(p)));continue
                    if len(shape)!=2 or s.axes!='YX':continue
                m=re.match(r'^(.*?)(\d+)([^\d]*)$',p.stem)
                key=(p.parent,m[1] if m else p.stem,m[3] if m else '',p.suffix.lower())
                groups.setdefault(key,[]).append(p)
            except Exception:continue
    for key,fs in groups.items():
        fs=sorted(fs,key=natural); nums=[int(re.match(r'^(.*?)(\d+)([^\d]*)$',p.stem)[2]) for p in fs if re.match(r'^(.*?)(\d+)([^\d]*)$',p.stem)]
        warning=' / 連番欠落または重複' if len(nums)>1 and any(b-a!=1 for a,b in zip(nums,nums[1:])) else ''
        result.append(dict(label=f'{fs[0]} ～ {fs[-1].name} ({len(fs)}枚){warning}',path=str(fs[0]),files=list(map(str,fs))))
    return sorted(result,key=lambda d:natural(d['label']))

def orient(a,spacing,order='XYZ',flips=(False,False,False),reverse=False):
    if reverse:a=a[::-1]
    axes=tuple('ZYX'.index(c) for c in order[::-1]); a=a.transpose(axes); sp=tuple(spacing[i] for i in axes)
    return a[tuple(slice(None,None,-1 if f else 1) for f in flips[::-1])],sp

def group_candidates(candidates):
    buckets={}
    for d in candidates:
        if not d.get('files'):continue
        p=Path(d['files'][0]); buckets.setdefault(p.parent,[]).append(d)
    return [dict(label=f'{p} / 複数撮影をZ連結 ({len(ds)}グループ)',groups=ds) for p,ds in buckets.items() if len(ds)>1]

def flatten_groups(groups):
    files=[]
    for g in groups:
        if not g.get('enabled',True):continue
        fs=list(g['files']); fs=fs[::-1] if g.get('reverse') else fs
        start=int(g.get('start',0)); end=int(g.get('end',0))
        if start+end>=len(fs):raise ValueError('除外枚数が多すぎます')
        files.extend(fs[start:len(fs)-end])
    if not files:raise ValueError('グループを選択してください')
    return files
