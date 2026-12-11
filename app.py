import sys,json,traceback,itertools
from pathlib import Path
import numpy as np
from PySide6 import QtWidgets as Q, QtCore as C, QtGui as G
from pyvistaqt import QtInteractor
from view_keys import install_views
from core import open_volume,reduce,mask,mesh
import tifffile
from discovery import discover,orient,group_candidates,flatten_groups
COLORS=['#4c9ee8','#e6ad49','#53bd91','#d779a8','#aa91e8']
class Condition(Q.QDockWidget):
    def __init__(self,main,d=None):
        super().__init__('抽出条件',main); self.main=main; self.d=d or {'lo':0,'hi':65535,'points':[],'color':COLORS[len(main.conditions)%len(COLORS)],'enabled':True}; w=Q.QWidget(); l=Q.QVBoxLayout(w); self.setWidget(w)
        self.view=QtInteractor(w); install_views(self.view); l.addWidget(self.view.interactor,1)
        self.lo=Q.QDoubleSpinBox(); self.hi=Q.QDoubleSpinBox()
        for s,key in [(self.lo,'lo'),(self.hi,'hi')]: s.setRange(-1e15,1e15); s.setDecimals(5); s.setValue(self.d[key]); l.addWidget(Q.QLabel('濃度下限' if key=='lo' else '濃度上限')); l.addWidget(s); s.valueChanged.connect(self.changed)
        self.enabled=Q.QCheckBox('統合に含める'); self.enabled.setChecked(self.d['enabled']); l.addWidget(self.enabled); self.enabled.toggled.connect(self.changed)
        self.points=Q.QListWidget(); l.addWidget(self.points); self.showpoints()
        for label,fn in [('断面から点を取得',lambda:main.sample(self)),('内部観察・3D点取得',lambda:main.inspect(self)),('選択点を削除',self.delete),('個別・統合プレビュー更新',main.refresh)]: b=Q.QPushButton(label); b.clicked.connect(fn); b.setShortcut(G.QKeySequence({"断面から点を取得":"Alt+S","内部観察・3D点取得":"Alt+I","選択点を削除":"Alt+D","個別・統合プレビュー更新":"Alt+R"}.get(label,''))); b.setToolTip(label+' ('+b.shortcut().toString(G.QKeySequence.SequenceFormat.NativeText)+')'); l.addWidget(b)
    def changed(self,*args): self.d.update(lo=self.lo.value(),hi=self.hi.value(),enabled=self.enabled.isChecked()); self.main.dirty=True
    def showpoints(self):
        self.points.clear()
        for p in self.d['points']: self.points.addItem(str(p))
    def fit(self):
        if self.d['points']:
            vals=[p[3] for p in self.d['points']]; self.lo.setValue(min(vals)); self.hi.setValue(max(vals))
        self.showpoints()
    def delete(self):
        i=self.points.currentRow()
        if i>=0: self.d['points'].pop(i); self.fit()
class Main(Q.QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('CT Surface Studio 0.8'); self.resize(1300,850); self.conditions=[]; self.a=None; self.b=None; self.result=None; self.dirty=True; self.view=QtInteractor(self); install_views(self.view); self.setCentralWidget(self.view.interactor)
        self.export_k=1; self.fill_cavities=True; self.setAcceptDrops(True); self.groups=None; self.files=None; self.order='XYZ'; self.flips=[False]*3; self.reverse=False
        bar=self.addToolBar('操作')
        for label,fn in [('RAW / TIFFを開く',self.load),('フォルダを開く',self.folder),('撮影順変更',self.reorder_groups),('軸・読み込みプレビュー',self.orientation),('条件追加',self.add),('統合更新',self.refresh),('内部空洞の設定',self.cavity_setting),('STL出力',self.export),('間引き保存',self.save_reduced),('作業保存',self.save),('作業再開',self.restore)]: action=bar.addAction(label,fn); action.setShortcut(G.QKeySequence({"RAW / TIFFを開く":"Ctrl+O","フォルダを開く":"Ctrl+Shift+O","撮影順変更":"Ctrl+G","軸・読み込みプレビュー":"Ctrl+Shift+A","条件追加":"Ctrl+N","統合更新":"Ctrl+R","内部空洞の設定":"Ctrl+Shift+H","STL出力":"Ctrl+E","間引き保存":"Ctrl+Shift+E","作業保存":"Ctrl+S","作業再開":"Ctrl+Shift+S"}.get(label,''))); action.setToolTip(label+' ('+action.shortcut().toString(G.QKeySequence.SequenceFormat.NativeText)+')')
    def error(self,e): Q.QMessageBox.critical(self,'エラー',str(e))
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and len(e.mimeData().urls())==1 and Path(e.mimeData().urls()[0].toLocalFile()).is_dir():e.acceptProposedAction()
    def dropEvent(self,e):
        self.folder(e.mimeData().urls()[0].toLocalFile());e.acceptProposedAction()
    def folder(self,p=None):
        if not isinstance(p,str):p=Q.QFileDialog.getExistingDirectory(self,'CTフォルダ')
        if not p:return
        try:
            candidates=discover(p); candidates=group_candidates(candidates)+candidates
            if not candidates:raise ValueError('対応データが見つかりません')
            labels=[d['label'] for d in candidates]; label,ok=Q.QInputDialog.getItem(self,'検出データ','読み込むデータ（別候補は結合しません）',labels,0,False)
            if ok:
                candidate=candidates[labels.index(label)]
                if candidate.get("groups"):
                    groups=self.group_dialog(candidate["groups"])
                    if groups is None:return
                    fs=flatten_groups(groups);candidate=dict(path=fs[0],files=fs,groups=groups)
                self.load(candidate)
        except Exception as e:self.error(e)
    def group_dialog(self,groups):
        import copy
        groups=copy.deepcopy(groups); dlg=Q.QDialog(self);dlg.setWindowTitle('撮影グループのZ連結');dlg.resize(850,500);l=Q.QVBoxLayout(dlg)
        l.addWidget(Q.QLabel('上から順にZ方向へ連結。重複や位置ずれは自動補正しません。'))
        table=Q.QTableWidget();table.setColumnCount(5);table.setHorizontalHeaderLabels(['撮影グループ','使用','連番逆順','先頭除外','末尾除外']);table.horizontalHeader().setSectionResizeMode(0,Q.QHeaderView.ResizeMode.Stretch);l.addWidget(table)
        def draw(index=0):
            table.setRowCount(len(groups))
            for i,g in enumerate(groups):
                item=Q.QTableWidgetItem(g['label']);item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable);table.setItem(i,0,item)
                for col,key,default in [(1,'enabled',True),(2,'reverse',False)]:
                    w=Q.QCheckBox();w.setChecked(g.get(key,default));w.toggled.connect(lambda v,g=g,key=key:g.__setitem__(key,v));table.setCellWidget(i,col,w)
                for col,key in [(3,'start'),(4,'end')]:
                    w=Q.QSpinBox();w.setRange(0,len(g['files'])-1);w.setValue(g.get(key,0));w.valueChanged.connect(lambda v,g=g,key=key:g.__setitem__(key,v));table.setCellWidget(i,col,w)
            table.selectRow(max(0,min(index,len(groups)-1)))
        def move(delta):
            i=table.currentRow();j=i+delta
            if 0<=i<len(groups) and 0<=j<len(groups):groups[i],groups[j]=groups[j],groups[i];draw(j)
        def reverse_groups():groups.reverse();draw()
        def reverse_inner():
            value=not all(g.get('reverse',False) for g in groups)
            for g in groups:g['reverse']=value
            draw()
        def accept():
            try:flatten_groups(groups);dlg.accept()
            except Exception as e:self.error(e)
        row=Q.QHBoxLayout();l.addLayout(row)
        for label,fn in [('上へ',lambda:move(-1)),('下へ',lambda:move(1)),('グループ順を反転',reverse_groups),('全グループ内の連番を反転',reverse_inner),('適用・プレビューへ',accept),('キャンセル',dlg.reject)]:
            b=Q.QPushButton(label);b.clicked.connect(fn);b.setShortcut(G.QKeySequence({"上へ":"Alt+Up","下へ":"Alt+Down","グループ順を反転":"Alt+G","全グループ内の連番を反転":"Alt+R","適用・プレビューへ":"Alt+A","キャンセル":"Esc"}.get(label,''))); b.setToolTip(label+' ('+b.shortcut().toString(G.QKeySequence.SequenceFormat.NativeText)+')');row.addWidget(b)
        draw();return groups if dlg.exec() else None
    def reorder_groups(self):
        if not self.groups:return
        groups=self.group_dialog(self.groups)
        if groups is None:return
        try:
            fs=flatten_groups(groups);source=open_volume(fs[0],files=fs)
            if any(c.d['points'] for c in self.conditions) and Q.QMessageBox.question(self,'確認','サンプル点の座標を消去します。濃度条件は保持します。')!=Q.QMessageBox.StandardButton.Yes:return
            self.source=source;self.files=fs;self.p=fs[0];self.groups=groups
            for c in self.conditions:c.d['points']=[];c.showpoints();c.view.clear()
            self.apply_orientation();self.orientation()
        except Exception as e:self.error(e)
    def load(self,candidate=None):
        if not isinstance(candidate,dict):
            p,_=Q.QFileDialog.getOpenFileName(self,'RAWまたはTIFF','','Volume (*.raw *.tif *.tiff);;All (*)')
            if not p:return
            candidate=dict(path=p)
        p=candidate['path']; files=candidate.get('files')
        try:
            shape=None; dtype=candidate.get('dtype','<u2')
            if Path(p).suffix.lower() not in ('.tif','.tiff'):
                st,ok=Q.QInputDialog.getText(self,'RAW','X,Y,Z（ボクセル数）',text=','.join(map(str,candidate.get('shape_xyz',[]))))
                if not ok:return
                shape=tuple(map(int,st.split(',')))[::-1]; types=list(dict.fromkeys([dtype,'<u2','>u2','u1','<i2','<f4','>f4']));dtype,ok=Q.QInputDialog.getItem(self,'型','データ型',types,0,False)
                if not ok:return
            st,ok=Q.QInputDialog.getText(self,'実寸','X,Y,Z ボクセル寸法 (mm) ※必ず確認',text=','.join(map(str,candidate.get('spacing_xyz_mm',[0.1]*3))))
            if not ok:return
            k,ok=Q.QInputDialog.getInt(self,'プレビュー解像度','各軸の間引き係数（STL出力とは独立）',2,1,16)
            if not ok:return
            self.setup(p,shape,dtype,tuple(map(float,st.split(',')))[::-1],k,files);self.groups=candidate.get('groups');self.orientation()
        except Exception as e:self.error(e)
    def setup(self,p,shape,dtype,spacing,k,files=None,order='XYZ',flips=None,reverse=False):
        a=open_volume(p,shape,dtype,files)
        if a.ndim!=3 or len(spacing)!=3 or min(spacing)<=0:raise ValueError('3D寸法を確認してください')
        for c in self.conditions:self.removeDockWidget(c);c.deleteLater()
        self.conditions=[]; self.groups=None; self.source=a; self.p=p; self.shape=shape; self.dtype=dtype; self.source_spacing=tuple(spacing); self.files=files; self.k=k; self.order=order; self.flips=flips or [False]*3; self.reverse=reverse; self.apply_orientation();self.add()
    def apply_orientation(self):
        self.a,self.spacing=orient(self.source,self.source_spacing,self.order,self.flips,self.reverse);self.b=self.a[::self.k,::self.k,::self.k];self.result=None;self.dirty=True;self.view.clear();self.statusBar().showMessage(f'XYZ {self.a.shape[::-1]} / mm {self.spacing[::-1]} / 処理 {self.b.shape[::-1]}')
    def orientation(self):
        if self.a is None:return
        import pyvista as pv
        dlg=Q.QDialog(self);dlg.setWindowTitle('読み込み確認・軸設定');dlg.resize(1050,750);l=Q.QVBoxLayout(dlg);row=Q.QHBoxLayout();l.addLayout(row)
        order=Q.QComboBox();order.addItems([''.join(x) for x in itertools.permutations('XYZ')]);order.setCurrentText(self.order);row.addWidget(Q.QLabel('新XYZに対応する元の軸'));row.addWidget(order)
        flips=[Q.QCheckBox(x+'反転') for x in 'XYZ'];rev=Q.QCheckBox('元Z連番を逆順');rev.setChecked(self.reverse)
        for w,v in zip(flips,self.flips):w.setChecked(v);row.addWidget(w)
        row.addWidget(rev);info=Q.QLabel();l.addWidget(info);view=QtInteractor(dlg);install_views(view);l.addWidget(view.interactor,1)
        def draw(*args):
            a,sp=orient(self.source,self.source_spacing,order.currentText(),[w.isChecked() for w in flips],rev.isChecked());k=max(1,int(np.ceil(max(a.shape)/128)));b=np.asarray(a[::k,::k,::k]);finite=b[np.isfinite(b)];view.clear()
            info.setText(f'XYZ {a.shape[::-1]} / voxel mm {sp[::-1]} / 簡易表示 1/{k}')
            if not finite.size:return
            lo,hi=np.percentile(finite,[2,98]);grid=pv.ImageData(dimensions=b.shape[::-1],spacing=tuple(np.array(sp)[::-1]*k));grid.point_data['density']=b.ravel();view.add_mesh(grid.slice_orthogonal(),scalars='density',cmap='gray',clim=(lo,hi) if hi>lo else None);view.add_axes();view.reset_camera()
        def surface():
            a,sp=orient(self.source,self.source_spacing,order.currentText(),[w.isChecked() for w in flips],rev.isChecked());k=max(1,int(np.ceil(max(a.shape)/128)));b=np.asarray(a[::k,::k,::k]);v=b[np.isfinite(b)]
            if not v.size:return
            threshold=float(np.percentile(v,50));t,ok=Q.QInputDialog.getDouble(dlg,'簡易表面','濃度下限（確認用）',threshold,-1e15,1e15,5)
            if ok:
                obj=mesh(np.isfinite(b)&(b>=t),np.array(sp)*k,False);view.clear()
                if obj is not None:view.add_mesh(obj,color='lightgray');view.add_axes();view.reset_camera()
        for w in [order,*flips,rev]:
            (w.currentTextChanged if w is order else w.toggled).connect(draw)
        buttons=Q.QHBoxLayout();l.addLayout(buttons)
        for label,fn in [('XYZ断面',draw),('簡易3D生成',surface),('適用',dlg.accept),('キャンセル',dlg.reject)]:
            b=Q.QPushButton(label);b.clicked.connect(fn);b.setShortcut(G.QKeySequence({"XYZ断面":"Alt+X","簡易3D生成":"Alt+3","適用":"Alt+A","キャンセル":"Esc"}.get(label,''))); b.setToolTip(label+' ('+b.shortcut().toString(G.QKeySequence.SequenceFormat.NativeText)+')');buttons.addWidget(b)
        draw();accepted=dlg.exec();view.close()
        if accepted:
            new=(order.currentText(),[w.isChecked() for w in flips],rev.isChecked())
            if new!=(self.order,self.flips,self.reverse):
                if any(c.d['points'] for c in self.conditions) and Q.QMessageBox.question(self,'確認','軸変更によりサンプル点の座標を消去します。濃度条件は保持します。')!=Q.QMessageBox.StandardButton.Yes:return
                self.order,self.flips,self.reverse=new
                for c in self.conditions:c.d['points']=[];c.showpoints();c.view.clear()
                self.apply_orientation()
    def add(self,d=None):
        if self.a is None:return
        if not isinstance(d,dict):d=None
        c=Condition(self,d); self.conditions.append(c); c.setObjectName('condition'+str(len(self.conditions))); c.setWindowTitle('抽出条件 '+str(len(self.conditions))); self.addDockWidget(C.Qt.DockWidgetArea.RightDockWidgetArea,c); c.setFloating(True); c.resize(480,650); c.show(); self.dirty=True
    def inspect(self,c):
        from inspection import inspect_surface
        try: inspect_surface(self,c)
        except Exception as e:self.error(e)
    def sample(self,c):
        import pyvista as pv
        dlg=Q.QDialog(self); dlg.setWindowTitle('断面をクリックして濃度取得'); dlg.resize(750,650); l=Q.QVBoxLayout(dlg); view=QtInteractor(dlg); l.addWidget(view.interactor); z=Q.QSlider(C.Qt.Orientation.Horizontal); z.setRange(0,self.b.shape[0]-1); l.addWidget(z); label=Q.QLabel();l.addWidget(label)
        def draw():
            view.clear(); a=np.asarray(self.b[z.value()]); grid=pv.ImageData(dimensions=(a.shape[1],a.shape[0],1));grid.point_data['density']=a.ravel();view.add_mesh(grid,scalars='density',cmap='gray',show_scalar_bar=False);view.view_xy();view.enable_parallel_projection();label.setText(f'Z = {z.value()}')
        def pick(p):
            x,y=map(lambda t:int(round(t)),p[:2]); zz=z.value()
            if 0<=x<self.b.shape[2] and 0<=y<self.b.shape[1]: c.d['points'].append([x*self.k,y*self.k,zz*self.k,float(self.b[zz,y,x])]);c.fit();label.setText(f'濃度 {self.b[zz,y,x]}')
        z.valueChanged.connect(draw);draw();view.enable_point_picking(callback=pick,use_picker=False,show_message=False);dlg.exec();view.close()
    def cavity_setting(self):
        self.fill_cavities=Q.QMessageBox.question(self,'内部空洞','閉じた内部空洞を埋めますか？')==Q.QMessageBox.StandardButton.Yes
        self.dirty=True
    def refresh(self):
        if self.b is None:return
        try:
            Q.QApplication.setOverrideCursor(C.Qt.CursorShape.WaitCursor); self.result=None; self.dirty=True; union=np.zeros(self.b.shape,bool); sp=np.array(self.spacing)*self.k
            for c in self.conditions:
                if c.d['lo']>c.d['hi']:raise ValueError('濃度上下限が逆です')
                m=mask(self.b,c.d['lo'],c.d['hi']); c.view.clear(); obj=mesh(m,sp,False)
                if obj is not None:c.view.add_mesh(obj,color=c.d['color']);c.view.reset_camera()
                if c.d['enabled']:union|=m
            self.result=mesh(union,sp,self.fill_cavities);self.view.clear()
            if self.result is not None:self.view.add_mesh(self.result,color='lightgray');self.view.reset_camera()
            self.dirty=False
        except Exception as e:self.error(e)
        finally:Q.QApplication.restoreOverrideCursor()
    def export(self):
        if self.a is None:return
        enabled=[c.d.copy() for c in self.conditions if c.d['enabled']]
        if not enabled:self.error('統合対象の抽出条件がありません');return
        if any(d['lo']>d['hi'] for d in enabled):self.error('濃度上下限が逆です');return
        k,ok=Q.QInputDialog.getInt(self,'STL出力解像度','各軸の間引き係数（1 = 元の解像度）',self.export_k,1,16)
        if not ok:return
        volume=self.a[::k,::k,::k]
        count=int(np.prod(volume.shape,dtype=np.int64))
        if Q.QMessageBox.question(self,'出力確認',f'出力XYZ: {volume.shape[::-1]}\nボクセル寸法(mm): {tuple((np.array(self.spacing)*k)[::-1])}\nボクセル数: {count:,}\n高解像度では多量のRAMと処理時間が必要です。続行しますか？')!=Q.QMessageBox.StandardButton.Yes:return
        p,_=Q.QFileDialog.getSaveFileName(self,'STL保存','','STL (*.stl)')
        if not p:return
        self.export_k=k
        try:
            Q.QApplication.setOverrideCursor(C.Qt.CursorShape.WaitCursor)
            union=np.zeros(volume.shape,bool)
            for d in enabled:
                union|=mask(volume,d['lo'],d['hi'])
            obj=mesh(union,np.array(self.spacing)*k,self.fill_cavities)
            if obj is None:raise ValueError('指定条件で出力できる表面がありません')
            obj.save(str(Path(p).with_suffix('.stl')))
            self.statusBar().showMessage(f'STL保存完了（出力間引き {k} / プレビュー {self.k}）')
        except Exception as e:self.error(e)
        finally:Q.QApplication.restoreOverrideCursor()
    def save_reduced(self):
        if self.a is None:return
        k,ok=Q.QInputDialog.getInt(self,'間引き','各軸係数',2,1,16)
        if not ok:return
        method,ok=Q.QInputDialog.getItem(self,'方式','方式',['sample','mean','median'],0,False)
        if not ok:return
        p,_=Q.QFileDialog.getSaveFileName(self,'保存','','RAW (*.raw);;TIFF (*.tiff)')
        if not p:return
        try:
            if Path(p).resolve() in {Path(f).resolve() for f in (self.files or [self.p])}:raise ValueError('元データは上書きできません')
            shape=tuple((n+k-1)//k for n in self.a.shape); import tempfile
            with tempfile.TemporaryFile() as f:
                out=np.memmap(f,mode='w+',dtype=self.a.dtype,shape=shape);reduce(self.a,k,method,out)
                if Path(p).suffix.lower() in ('.tif','.tiff'):tifffile.imwrite(p,out,bigtiff=True,photometric='minisblack')
                else:out.tofile(p)
                Path(p+'.json').write_text(json.dumps({'shape_xyz':shape[::-1],'spacing_xyz_mm':list((np.array(self.spacing)*k)[::-1]),'dtype':out.dtype.str,'method':method,'origin_offset_xyz_mm':list((np.array(self.spacing)*(k-1)/2)[::-1]) if method!='sample' else [0,0,0]},indent=2))
        except Exception as e:self.error(e)
    def save(self):
        if self.a is None:return
        p,_=Q.QFileDialog.getSaveFileName(self,'作業保存','','JSON (*.json)')
        if p:Path(p).write_text(json.dumps(dict(path=self.p,shape=self.shape,dtype=self.dtype,spacing=self.source_spacing,k=self.k,files=self.files,groups=self.groups,order=self.order,flips=self.flips,reverse=self.reverse,conditions=[c.d for c in self.conditions],fill_cavities=self.fill_cavities,export_k=self.export_k,layout=bytes(self.saveState().toBase64()).decode()),indent=2))
    def restore(self):
        p,_=Q.QFileDialog.getOpenFileName(self,'作業再開','','JSON (*.json)')
        if not p:return
        try:
            d=json.loads(Path(p).read_text());self.setup(d['path'],d['shape'],d['dtype'],d['spacing'],d['k'],d.get('files'),d.get('order','XYZ'),d.get('flips'),d.get('reverse',False));c=self.conditions.pop();self.removeDockWidget(c);c.deleteLater();self.groups=d.get('groups');self.fill_cavities=d.get('fill_cavities',True);self.export_k=max(1,min(16,int(d.get('export_k',1))))
            for c in d['conditions']:self.add(c)
            self.restoreState(C.QByteArray.fromBase64(d['layout'].encode()));self.refresh()
        except Exception as e:self.error(e)
if __name__=='__main__':
    app=Q.QApplication(sys.argv);w=Main();w.show();sys.exit(app.exec())
