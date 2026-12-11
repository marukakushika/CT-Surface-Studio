import numpy as np
from scipy import ndimage as ndi
from skimage.measure import marching_cubes
import tifffile
import json
from pathlib import Path

def open_volume(p, shape=None, dtype='<u2', files=None):
    p=Path(p)
    if files or p.is_dir():
        from discovery import natural
        files=[Path(f) for f in files] if files else sorted(p.glob('*.tif*'),key=natural)
        if not files: raise ValueError('TIFFがありません')
        import tempfile
        a=tifffile.imread(files[0]); out=np.memmap(tempfile.TemporaryFile(),dtype=a.dtype,mode='w+',shape=(len(files),*a.shape))
        for i,f in enumerate(files):
            b=tifffile.imread(f)
            if b.shape!=a.shape or b.dtype!=a.dtype:raise ValueError(f"TIFF寸法・型不一致: {f}")
            out[i]=b
        return out
    if p.suffix.lower() in ('.tif','.tiff'):
        return tifffile.imread(p,out='memmap')
    if not shape or p.stat().st_size != np.prod(shape)*np.dtype(dtype).itemsize: raise ValueError('RAWサイズと指定寸法・型が一致しません')
    return np.memmap(p,dtype=dtype,mode='r',shape=shape)

def reduce(a,k,method='sample',out=None):
    shape=tuple((n+k-1)//k for n in a.shape)
    if out is None: out=np.empty(shape,a.dtype)
    for z in range(shape[0]):
        if method=='sample': out[z]=a[z*k,::k,::k]; continue
        b=np.asarray(a[z*k:min((z+1)*k,a.shape[0])]); pads=[(0,(-n)%k) for n in b.shape]; b=np.pad(b,pads,mode='edge'); b=b.reshape(1,k,shape[1],k,shape[2],k)
        v=(np.mean if method=='mean' else np.median)(b,axis=(1,3,5))[0]
        out[z]=np.rint(v) if np.issubdtype(a.dtype,np.integer) else v
    return out

def mask(a,lo,hi):
    m=np.empty(a.shape,bool)
    for z in range(a.shape[0]): m[z]=(a[z]>=lo)&(a[z]<=hi)
    return m

def mesh(m,spacing,fill=True):
    if fill: m=ndi.binary_fill_holes(m)
    if not m.any(): return None
    v,f,_,_=marching_cubes(np.pad(m,1).astype(np.uint8),.5,spacing=spacing)
    v=(v-np.asarray(spacing))[:,::-1]; f=f[:,::-1]
    import pyvista as pv
    return pv.PolyData(v,np.column_stack((np.full(len(f),3),f)).ravel())
