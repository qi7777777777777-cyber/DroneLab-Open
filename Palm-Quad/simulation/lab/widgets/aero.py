"""CCBlade hover experiments, using snapshots of the two upstream pages."""
import json
import math
import os
from pathlib import Path
from PySide6.QtCore import QProcessEnvironment, Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QSpinBox,QTableWidget,QTableWidgetItem,QHeaderView,QCheckBox,QFileDialog)
import pyqtgraph as pg
from widgets.solver_job import SolverJob

ROOT = Path(os.getenv("LOCALAPPDATA",Path.home()))/"DroneLab"/"solvers"
DEFAULT_POLAR = [[a,1.2*math.tanh(.09*a),.012+.02*(.1*a)**2] for a in range(-90,91,2)]


def polar_rows(text):
    rows=[]
    for line in text.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        a,cl,cd=map(float,line.replace(","," ").split())
        if not all(map(math.isfinite,(a,cl,cd))) or cd<0 or rows and a<=rows[-1][0]:
            raise ValueError("角度须递增，阻力非负，各列有限")
        rows.append([a,cl,cd])
    if not 3<=len(rows)<=2000 or not rows[0][0]<0<rows[-1][0]:
        raise ValueError("需要 3–2000 行，覆盖正负攻角")
    return rows


class AeroPage(QWidget):
    def __init__(self, lab):
        super().__init__()
        self.lab=lab
        self.job=SolverJob(self,self.clear)
        self.last=None
        self.polar=DEFAULT_POLAR
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("零来流 · 从桨叶几何页读取当前设计。默认升阻曲线为虚构示例，不能用于选型。"))
        bar=QHBoxLayout()
        layout.addLayout(bar)
        self.speed=QSpinBox()
        self.speed.setRange(50,30000)
        self.speed.setValue(4000)
        self.speed.setSuffix(" RPM")
        self.compare=QCheckBox("确认同型号 · 对比静态表全部测点")
        self.compare.toggled.connect(lambda on:self.speed.setEnabled(not on))
        self.speed.valueChanged.connect(lambda:self.clear())
        self.compare.toggled.connect(lambda:self.clear())
        bar.addWidget(self.speed)
        bar.addWidget(self.compare)
        for title,fn in [("导入极曲线",self.load),("示例极曲线",self.reset),("运行 CCBlade",self.run),("取消",lambda:self.clear("已取消"))]:
            b=QPushButton(title)
            b.clicked.connect(fn)
            bar.addWidget(b)
        self.src=QLabel("示例 · CL = 1.2 tanh(0.09α)，CD = 0.012 + 0.0002α²，α 用度")
        layout.addWidget(self.src)
        self.status=QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.plot=pg.PlotWidget(background="#101927")
        self.plot.addLegend()
        self.plot.setLabel("bottom","半径","m")
        self.plot.setLabel("left","单叶分布载荷","N/m")
        self.plot.showGrid(x=True,y=True,alpha=.18)
        layout.addWidget(self.plot,3)
        self.table=QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(["RPM","推力 N","扭矩 N·m","轴功率 W","加密 ΔT","推力误差","轴功率误差"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.currentCellChanged.connect(self.draw)
        layout.addWidget(self.table,2)
        self.clear()

    def load(self):
        path,_=QFileDialog.getOpenFileName(self,"导入无表头三列文本 · 攻角(度), CL, CD")
        if not path:
            return
        self.clear()
        try:
            self.polar=polar_rows(Path(path).read_text(encoding="utf-8-sig"))
            self.src.setText("自定义极曲线 · "+Path(path).name+" · 请核对翼型与雷诺数")
        except Exception as exc:
            self.clear("未导入，保留原极曲线 · "+str(exc))

    def reset(self):
        self.clear()
        self.polar=DEFAULT_POLAR
        self.src.setText("示例 · CL = 1.2 tanh(0.09α)，CD = 0.012 + 0.0002α²，α 用度")

    def clear(self,msg="选择转速或勾选实测对比，点击运行。可点选表格行查看分布载荷。"):
        self.job.stop()
        self.last=None
        self.status.setText(msg)
        self.table.setRowCount(0)
        self.plot.clear()

    def snapshot(self):
        g=self.lab.blade.geometry_data()
        ds=self.lab.static.current_analysis if self.compare.isChecked() else None
        if self.compare.isChecked():
            if ds is None or ds.dataset.is_fictional or not math.isclose(ds.diameter_m,g['diameter'],abs_tol=1e-6):
                raise ValueError("须先导入同直径真实静态表，并确认几何匹配")
            if len(ds.dataset.rows)>300:
                raise ValueError("批量计算最多 300 点")
        rpms=[p.rpm for p in ds.dataset.rows] if ds else [self.speed.value()]
        return dict(geom=g,polar=self.polar,rho=ds.air_density_kg_m3 if ds else 1.225,
                    rpms=rpms,n=32,ref=ds.dataset.sha256 if ds else "")

    def run(self):
        self.clear("正在计算 32 / 64 等分网格…")
        try:
            x=self.snapshot()
            env=QProcessEnvironment.systemEnvironment()
            env.insert("JULIA_DEPOT_PATH",str(ROOT/"depot"))
            self.job.run(ROOT/"julia-1.10.10/bin/julia.exe",["--startup-file=no","--project="+str(ROOT/"cc"),Path(__file__).resolve().parents[1]/"aero.jl"],
                         json.dumps(x).encode(),lambda result:self.show_result(x,result),90000,env)
        except Exception as exc:
            self.clear(str(exc))

    def show_result(self,x,out):
        if self.snapshot()!=x:
            return self.clear("输入已更改，请重算")
        d=x['geom']['diameter']
        self.table.setRowCount(len(out["cases"]))
        worst=0
        for i,(case,coarse) in enumerate(zip(out["cases"],out["coarse"],strict=True)):
            t=case['T']
            rpm=case['rpm']
            if t<=0 or case['Q']<=0:
                raise ValueError("该工况未得到正向推力和扭矩")
            err=abs(coarse/t-1)
            worst=max(worst,err)
            vals=[f"{rpm:g}",f"{t:.5g}",f"{case['Q']:.5g}",f"{case['P']:.5g}",f"{err:.2%}","—","—"]
            if x['ref']:
                row=self.lab.static.current_dataset.rows[i]
                for j,ref in enumerate([row.ct*x['rho']*(rpm/60)**2*d**4,row.cp*x['rho']*(rpm/60)**3*d**5]):
                    if ref:
                        vals[5+j]=f"{case[('T','P')[j]]/ref-1:+.2%}"
            for j,s in enumerate(vals):
                self.table.setItem(i,j,QTableWidgetItem(s))
        self.last=x,out
        state="网格检查通过" if worst<.02 else "网格未收敛，仅供探索"
        self.status.setText(f"{state} · 最大变化 {worst:.3%} · ρ={x['rho']:g} kg/m³ · {x['geom']['source']} · 极曲线未按雷诺数修正")
        self.table.setCurrentCell(0,0)
        self.draw()

    def draw(self,*args):
        self.plot.clear()
        if self.last and self.table.currentRow()>=0:
            case=self.last[1]['cases'][self.table.currentRow()]
            for k,color,label in [('normal','#39d9ff','法向'),('tangent','#ffb454','切向')]:
                self.plot.plot(case['r'],case[k],pen=pg.mkPen(color,width=2),name=label)

    def showEvent(self,event):
        if self.last:
            try:
                if self.snapshot()!=self.last[0]:
                    self.clear("上游输入已改变，请重算")
            except ValueError as exc:
                self.clear(str(exc))
        super().showEvent(event)
