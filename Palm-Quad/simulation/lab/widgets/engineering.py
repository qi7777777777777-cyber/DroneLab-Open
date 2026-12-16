"""Offline engineering pages. External solvers are never started at import."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabWidget
from widgets.flow import FlowPage
from widgets.flow_view import FlowViewPage
from widgets.multire import MultiRePage
from widgets.tunnel import TunnelPage
from widgets.foil import FoilPage
from widgets.vehicle import VehiclePage
from widgets.apc_library import ApcLibraryPage
from apc_library import section
import pyqtgraph as pg
from widgets.wake import WakePage
from widgets.structure import StructurePage
from widgets.aero import AeroPage
from PySide6.QtWidgets import QPushButton, QMessageBox
from widgets.blade import BladePage
from widgets.solver_job import SolverJob
import sys, json
from pathlib import Path
from widgets.static_props import StaticPropsPage


class EngineeringLab(QTabWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowFlag(Qt.Window, True)
        self.setWindowTitle("DroneLab   /   旋翼工程实验室   ·   离线分析")
        self.resize(1200, 690)
        self.static = StaticPropsPage()
        self.addTab(self.static, "V1.3   静态数据")
        self.blade = BladePage()
        self.check_button = QPushButton("OpenVSP · 截面往返校核")
        self.blade.actions.addWidget(self.check_button)
        self.check_button.clicked.connect(self.check_geometry)
        self.vsp = SolverJob(self, self.check_failed)
        self.addTab(self.blade, "V1.4   桨叶几何")
        self.aero = AeroPage(self)
        self.addTab(self.aero, "V1.5   气动力")
        self.structure = StructurePage(self)
        self.addTab(self.structure, "V1.6   结构")
        self.wake = WakePage(self)
        self.addTab(self.wake, "V1.7   尾流")
        self.vehicle = VehiclePage(self)
        self.addTab(self.vehicle, "V2.0   整机预算")
        self.apc = ApcLibraryPage(self)
        self.addTab(self.apc, "V2.1   APC")
        self.foil = FoilPage(self)
        self.addTab(self.foil, "V2.2   XFOIL")
        self.multi = MultiRePage(self)
        self.addTab(self.multi, "V2.3   多 Re")
        self.tunnel = TunnelPage(self)
        self.addTab(self.tunnel, "V2.4   风洞对照")
        self.flow = FlowPage(self)
        self.addTab(self.flow, "V2.5   FLOW")
        self.flow_view = FlowViewPage(self)
        self.addTab(self.flow_view, "V2.6   三维尾流")
        self.apc.transfer.clicked.connect(self.transfer_apc)
        self.apc.station_table.cellDoubleClicked.connect(self.preview)
        self.apc.station_table.setToolTip("双击查看该站位的近似截面")

    def preview(self, i, col):
        try:
            m = self.apc.current
            x, y = section(m, i).T
            self.profile = pg.PlotWidget(title=f"{m['model']}   r/R={m['stations'][i][0]:.4f} · 厚度缩放近似")
            self.profile.setAspectLocked()
            self.profile.plot(x, y, pen='c')
            self.profile.resize(780,320)
            self.profile.show()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "截面不可用", str(exc))

    def transfer_apc(self):
        m = self.apc.current
        rows = [row for row in m['stations'] if row[0]>=m['hub']]
        self.blade.spin_diameter.setValue(m['diameter'])
        self.blade.spin_blades.setValue(m['blades'])
        if self.blade.import_geom_text("\n".join(" ".join(map(str,r)) for r in rows),
                                       m["model"]+" · HUBTRA 外，弦线示意"):
            self.setCurrentWidget(self.blade)
        else:
            QMessageBox.warning(self, "几何未导入", "请检查轮毂半径和桨叶站位范围")

    def check_failed(self, error):
        self.check_button.setEnabled(True)
        QMessageBox.warning(self, "OpenVSP 未完成", "请核对几何与本机求解器。\n" + error)

    def check_geometry(self):
        try:
            g = self.blade.geometry_data()
        except ValueError as exc:
            return self.check_failed(str(exc))
        self.check_button.setEnabled(False)

        def show(result):
            self.check_button.setEnabled(True)
            if self.blade.geometry_data() != g:
                return self.check_failed("几何已改变，请重新校核。")
            state = "通过" if result["ok"] else "超出容差"
            QMessageBox.information(self, "几何校核 · " + state,
                f"{result['version']} · {result['stations']} 站\n"
                f"最大尺寸相对偏差 {result['relative']:.5%}，最大角度差 {result['twist']:.5f}°\n"
                "只对比半径、弦长和扭角设计曲线，不验证翼型、气动或强度。")
        self.vsp.run(sys.executable, [Path(__file__).resolve().parents[1]/"vsp_roundtrip.py"],
                     json.dumps(g).encode(), show)

    def closeEvent(self, event):
        if self.flow.job.proc:
            self.flow.clear("已取消")
        if self.multi.job.proc:
            self.multi.clear("已取消")
        if self.foil.job.proc:
            self.foil.clear("已取消")
        if self.wake.job.proc:
            self.wake.clear("已取消")
        if self.structure.job.proc:
            self.structure.clear("已取消")
        if self.aero.job.proc:
            self.aero.clear("已取消")
        self.vsp.stop()
        self.check_button.setEnabled(True)
        super().closeEvent(event)
