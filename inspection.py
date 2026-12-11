import numpy as np
from PySide6 import QtWidgets as Q, QtGui as G
from pyvistaqt import QtInteractor
from view_keys import install_views
from core import mask, mesh

def inspect_surface(main, condition):
    import pyvista as pv
    dlg=Q.QDialog(main)
    dlg.setWindowTitle('内部観察・3D濃度取得')
    dlg.resize(1100,800)
    layout=Q.QVBoxLayout(dlg)
    view=QtInteractor(dlg)
    install_views(view)
    layout.addWidget(view.interactor,1)
    status=Q.QLabel('右クリックで表面の濃度取得。切断面は観察専用。')
    layout.addWidget(status)
    row=Q.QHBoxLayout();layout.addLayout(row)
    sp=np.asarray(main.spacing)*main.k
    m=mask(main.b,condition.d['lo'],condition.d['hi'])
    original=mesh(m,sp,False)
    if original is None:
        view.close();main.error('抽出条件に該当する表面がありません');return
    planes=[]
    shown=original.copy()
    actor=view.add_mesh(shown,color=condition.d['color'],name='surface')
    view.add_axes();view.reset_camera()
    enabled=Q.QCheckBox('クリッピング有効');enabled.setChecked(True);enabled.setShortcut(G.QKeySequence('Alt+C'));enabled.setToolTip('クリッピング一時解除・再適用 (Alt+C)');row.addWidget(enabled)
    selector=Q.QComboBox();row.addWidget(selector)
    def redraw(*args):
        obj=original
        if enabled.isChecked():
            for p in planes:
                n=np.asarray(p['normal'])*(-1 if p['invert'] else 1)
                obj=obj.clip(normal=n,origin=p['origin'],invert=False)
                if not obj.n_cells:break
        shown.copy_from(obj)
        view.render()
    def add_plane():
        i=len(planes)
        p=dict(normal=(1,0,0),origin=original.center,invert=False)
        planes.append(p);selector.addItem('面 '+str(i+1));selector.setCurrentIndex(i)
        def changed(normal,origin):
            p.update(normal=normal,origin=origin);redraw()
        view.add_plane_widget(changed,normal=p['normal'],origin=p['origin'],bounds=original.bounds,implicit=True,normal_rotation=True,origin_translation=True)
    def invert():
        i=selector.currentIndex()
        if i>=0:planes[i]['invert']=not planes[i]['invert'];redraw()
    def reset():
        view.clear_plane_widgets();planes.clear();selector.clear();redraw()
    def pick(point):
        if point is None or not shown.n_cells:return
        point=np.asarray(point)
        # Marching cubes places surfaces between voxels. Prefer the nearest
        # material voxel belonging to the selected density range.
        zyx=point[::-1]/sp
        base=np.floor(zyx).astype(int)
        candidates=[]
        for dz in (0,1):
            for dy in (0,1):
                for dx in (0,1):
                    q=base+np.array([dz,dy,dx])
                    if np.all(q>=0) and np.all(q<main.b.shape) and m[tuple(q)]:
                        candidates.append((np.linalg.norm((q-zyx)*sp),q))
        if not candidates:return
        q=min(candidates,key=lambda x:x[0])[1]
        value=float(main.b[tuple(q)])
        condition.d['points'].append([*(q[::-1]*main.k).tolist(),value])
        condition.fit();status.setText('取得濃度: '+str(value))
    for label,fn in [('切断面追加',add_plane),('選択面を反転',invert),('全解除',reset)]:
        button=Q.QPushButton(label);button.clicked.connect(fn);button.setShortcut(G.QKeySequence({'切断面追加':'Alt+P','選択面を反転':'Alt+I','全解除':'Alt+X'}[label]));button.setToolTip(label+' ('+button.shortcut().toString(G.QKeySequence.SequenceFormat.NativeText)+')');row.addWidget(button)
    enabled.toggled.connect(redraw)
    view.enable_surface_point_picking(callback=pick,show_point=False,show_message=False,pickable_window=False)
    dlg.exec();view.close()
