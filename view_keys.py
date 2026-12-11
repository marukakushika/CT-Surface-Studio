from PySide6 import QtCore as C, QtGui as G, QtWidgets as Q
import numpy as np

def install_views(view):
    widget=view.interactor
    widget.setToolTip('テンキー（Num Lock ON）\n1: 正面 / 3: 右側面 / 7: 上面\nCtrl+1/3/7: 反対側\n2/8: 上下回転 / 4/6: 左右回転\n5: 平行・透視切替 / 9: 反対側')
    def operate(key, reverse=False):
        cam=view.camera
        if key in (1,3,7):
            direction,up={1:((0,-1,0),(0,0,1)),3:((1,0,0),(0,0,1)),7:((0,0,1),(0,1,0))}[key]
            center=np.asarray(cam.focal_point)
            distance=max(float(cam.distance),1e-6)
            cam.position=tuple(center+distance*np.asarray(direction)*(-1 if reverse else 1))
            cam.up=up
        elif key==5:
            if cam.parallel_projection:view.disable_parallel_projection()
            else:view.enable_parallel_projection()
        elif key==9:
            cam.Azimuth(180)
        elif key in (4,6):
            cam.Azimuth(15 if key==4 else -15)
        elif key in (2,8):
            cam.Elevation(15 if key==8 else -15)
            cam.OrthogonalizeViewUp()
        view.reset_camera_clipping_range()
        view.render()
    shortcuts=[]
    for key in range(1,10):
        for reverse in ([False,True] if key in (1,3,7) else [False]):
            seq=G.QKeySequence(('Ctrl+' if reverse else '')+'Num+'+str(key))
            s=G.QShortcut(seq,widget)
            s.setContext(C.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            s.activated.connect(lambda key=key,reverse=reverse:operate(key,reverse))
            shortcuts.append(s)
    widget._ct_view_shortcuts=shortcuts
