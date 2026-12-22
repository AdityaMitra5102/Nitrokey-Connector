"""Nitrokey Connector App — desktop client. Optional logo.svg beside this file."""
import csv
import hashlib
import os
import queue
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
import requests
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.subscription import SubscriptionClient
from azure.mgmt.web import WebSiteManagementClient

TITLE = 'Nitrokey Connector App'
DEVICES = {'Nitrokey 3A NFC':'NK3AN','Nitrokey 3A Mini':'NK3AM','Nitrokey 3C NFC':'NK3CN','Nitrokey Passkey':'NKPK'}
OPTIONS = ['Select', *DEVICES]
HEADERS = ['selected','userPrincipalName','displayName','shippingAddress','device']
ORDER_FIELDS = ['id','orderId','userPrincipal','shippingAddress','device','status','provisioned','timestamp']

class MultipleApps(Exception): pass
class ApiError(Exception): pass

def login_with_azure():
    credential = InteractiveBrowserCredential()
    try:
        credential.authenticate(scopes=['https://graph.microsoft.com/.default'])
        matches = []
        for sub in SubscriptionClient(credential).subscriptions.list():
            client = WebSiteManagementClient(credential, sub.subscription_id)
            suffix = hashlib.sha256(sub.subscription_id.encode()).hexdigest()[:10]
            name = f'nitrokey-connector-app-{suffix}'
            for site in client.web_apps.list():
                if 'functionapp' in (site.kind or '').lower() and name.lower() in site.name.lower():
                    matches.append((client, site))
        if not matches: raise LookupError('Nitrokey Connector not found in this Azure tenant.')
        if len(matches)>1: raise MultipleApps('Multiple matching Function Apps:\n'+'\n'.join(s.name for _,s in matches))
        client, site = matches[0]
        keys = client.web_apps.list_host_keys(site.id.split('/')[4], site.name)
        return f'https://{site.default_host_name}', keys.function_keys['default']
    finally:
        credential.close()

class API:
    def __init__(self,url,key):
        u=urlsplit(url.strip())
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):
            raise ValueError('Enter the HTTPS Function App base URL, without a path or query.')
        if not key.strip(): raise ValueError('Enter a function key.')
        self.url=url.strip().rstrip('/'); self.key=key.strip()
    def call(self,path,method='GET',**kwargs):
        try:
            r=requests.request(method,self.url+path,headers={'x-functions-key':self.key},timeout=(15,180),allow_redirects=False,**kwargs)
        except requests.RequestException as e:
            raise ApiError('Network request failed or timed out. Check connectivity.') from e
        if r.status_code==401: raise ApiError('HTTP 401: invalid or missing function key.')
        if r.status_code==403 and path=='/login': raise ApiError('Invalid Odoo token.')
        if not 200<=r.status_code<300:
            try: reason=r.json().get('reason','')
            except (ValueError,AttributeError): reason=''
            raise ApiError(f'HTTP {r.status_code}: {reason or "Request failed"}')
        if path=='/login': return r.text
        try: return r.json()
        except ValueError: raise ApiError('Unexpected non-JSON response.')
    def orders(self):
        groups=self.call('/orders'); result={'pending':[],'completed':[]}; errors=[]
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs={pool.submit(self.call,'/order',params={'orderId':oid}):(group,oid) for group in result for oid in groups[group]}
            for job in as_completed(jobs):
                group,oid=jobs[job]
                try:
                    items=job.result()
                    if not isinstance(items,list) or any(not isinstance(x,dict) for x in items): raise ApiError('Invalid order response')
                    result[group].extend(items)
                except Exception as e: errors.append(f'{oid}: {e}')
        return result,errors

def import_rows(path, users):
    lookup={u['userPrincipalName'].casefold():u for u in users}; out=[]; errors=[]; seen=set()
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.reader(f,strict=True); header=next(reader,[])
        if header not in (HEADERS,HEADERS[1:]): raise ValueError('Expected headers: '+','.join(HEADERS)+' (selected may be omitted).')
        for n,row in enumerate(reader,2):
            try:
                if len(row)!=len(header): raise ValueError('Incorrect column count')
                if len(header)==4: row=['true',*row]
                flag,upn,name,address,device=row; flag=flag.strip().casefold(); upn=upn.strip().casefold()
                if flag not in ('true','false'): raise ValueError('Checkbox must be true or false')
                if upn not in lookup: raise ValueError('Unknown user principal')
                if upn in seen: raise ValueError('Duplicate user principal')
                u=lookup[upn]
                if name.casefold()!=u['displayName'].casefold(): raise ValueError('Display name mismatch')
                d=next((x for x in OPTIONS if x.casefold()==device.strip().casefold()),None)
                if d is None: raise ValueError('Invalid device name')
                seen.add(upn); out.append(dict(zip(HEADERS,[flag=='true',u['userPrincipalName'],u['displayName'],address,d])))
            except ValueError as e: errors.append(f'Row {n}: {e}')
    if errors: raise ValueError('\n'.join(errors))
    return out

def payload(rows):
    selected=[r for r in rows if r['selected']]
    if not selected: raise ValueError('Select at least one user.')
    errors=[r['userPrincipalName'] for r in selected if r['device'] not in DEVICES or not r['shippingAddress'].strip()]
    if errors: raise ValueError('Select a device and enter a shipping address for:\n'+'\n'.join(errors))
    return {'orders':[{'userPrincipal':r['userPrincipalName'],'shippingAddress':r['displayName']+'\n'+r['shippingAddress'].strip(),'device':DEVICES[r['device']]} for r in selected]}

def display(v):
    if isinstance(v,bool): return 'true' if v else 'false'
    return '' if v is None else str(v)

def sortkey(v,field):
    if field=='timestamp':
        try: return (0,datetime.strptime(str(v)[:19],'%d/%m/%Y %H:%M:%S'))
        except ValueError: return (1,str(v))
    return (0,display(v).casefold())

AZURE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
<path d="M12 2H20L11 30H1Z" fill="#0078d4"/>
<path d="M20 2L31 30H15L20 22H25Z" fill="#1490df"/>
</svg>"""

KEY_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 128 128">
<path d="M54 52L114 112L126 100L114 88L104 98L94 88L104 78L65 39Z" fill="#E6A51C" stroke="#A96B0B" stroke-width="3"/>
<path d="M41 5A36 36 0 1 1 41 77A36 36 0 1 1 41 5Z M33 23A10 10 0 1 0 33 43A10 10 0 1 0 33 23Z" fill="#FFC83D" fill-rule="evenodd" stroke="#A96B0B" stroke-width="3"/>
</svg>"""

PLACEHOLDER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">
<rect x="1" y="1" width="126" height="126" fill="#e4e7eb" stroke="#87909a" stroke-width="2"/>
<g fill="none" stroke="#46515d" stroke-width="3" stroke-linejoin="round">
<rect x="35" y="35" width="58" height="58" rx="4"/>
<circle cx="51" cy="51" r="6"/>
<path d="M35 80L54 62L67 75L79 60L93 75"/>
</g></svg>"""


from PySide6 import QtCore as C, QtGui as G, QtWidgets as W, QtSvg
Qt=C.Qt

class ArrowComboBox(W.QComboBox):
    """Keep a visible dropdown indicator under the custom Qt stylesheet."""
    def paintEvent(self, event):
        super().paintEvent(event)
        opt = W.QStyleOptionComboBox()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(W.QStyle.ComplexControl.CC_ComboBox, opt, W.QStyle.SubControl.SC_ComboBoxArrow, self)
        center = rect.center()
        painter = G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        group = G.QPalette.ColorGroup.Active if self.isEnabled() else G.QPalette.ColorGroup.Disabled
        painter.setBrush(self.palette().color(group, G.QPalette.ColorRole.ButtonText))
        painter.drawPolygon(G.QPolygonF([C.QPointF(center.x()-4, center.y()-2), C.QPointF(center.x()+4, center.y()-2), C.QPointF(center.x(), center.y()+3)]))
        painter.end()

def icon_svg(source,size):
    renderer=QtSvg.QSvgRenderer(C.QByteArray(source.encode() if isinstance(source,str) else source))
    if not renderer.isValid(): return G.QIcon()
    pix=G.QPixmap(size,size); pix.fill(Qt.GlobalColor.transparent)
    painter=G.QPainter(pix); renderer.render(painter); painter.end()
    return G.QIcon(pix)

NAV_PATHS = {
    'Token': '<circle cx="8" cy="8" r="5"/><path d="m12 12 9 9m-5-5 3-3m0 6 3-3"/>',
    'Home': '<path d="M3 10 12 3l9 7v11h-6v-7H9v7H3z"/>',
    'New': '<path d="M3 3h2l3 12h11l3-9H6"/><circle cx="9" cy="20" r="1.5"/><circle cx="18" cy="20" r="1.5"/>',
    'Orders': '<rect x="5" y="5" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="5" rx="1"/><path d="M9 12h6M9 16h6"/>',
}

def nav_icon(name, color):
    return icon_svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{NAV_PATHS[name]}</svg>', 32)

class Model(C.QAbstractTableModel):
    changed=C.Signal()
    def __init__(self,rows,fields,editable=False):
        super().__init__(); self.rows=rows; self.fields=fields; self.editable=editable
    def rowCount(self,parent=C.QModelIndex()): return 0 if parent.isValid() else len(self.rows)
    def columnCount(self,parent=C.QModelIndex()): return 0 if parent.isValid() else len(self.fields)
    def headerData(self,i,o,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole and o==Qt.Orientation.Horizontal:
            return dict(zip(HEADERS,['Select','User principal','Display name','Shipping address','Device'])).get(self.fields[i],self.fields[i])
    def data(self,i,role=Qt.ItemDataRole.DisplayRole):
        if not i.isValid(): return None
        f=self.fields[i.column()]; v=self.rows[i.row()].get(f)
        if role==Qt.ItemDataRole.CheckStateRole and f=='selected': return Qt.CheckState.Checked if v else Qt.CheckState.Unchecked
        if role==Qt.ItemDataRole.DisplayRole: return '' if f=='selected' else ' '.join(display(v).splitlines())
        if role in (Qt.ItemDataRole.EditRole,Qt.ItemDataRole.UserRole,Qt.ItemDataRole.ToolTipRole): return display(v)
        if role==Qt.ItemDataRole.ForegroundRole and not self.editable and display(v).startswith(('https://','http://')): return G.QBrush(G.QColor('#328bd5'))
    def flags(self,i):
        flags=super().flags(i)
        if self.editable and i.isValid():
            f=self.fields[i.column()]
            if f=='selected': flags|=Qt.ItemFlag.ItemIsUserCheckable
            elif f in ('shippingAddress','device'): flags|=Qt.ItemFlag.ItemIsEditable
        return flags
    def setData(self,i,v,role=Qt.ItemDataRole.EditRole):
        if not self.editable or not i.isValid(): return False
        f=self.fields[i.column()]
        if f=='selected' and role==Qt.ItemDataRole.CheckStateRole: v=v in (Qt.CheckState.Checked,Qt.CheckState.Checked.value)
        elif role!=Qt.ItemDataRole.EditRole or f not in ('shippingAddress','device'): return False
        if f=='device' and v not in OPTIONS:return False
        self.rows[i.row()][f]=v; self.dataChanged.emit(i,i); self.changed.emit(); return True

class Proxy(C.QSortFilterProxyModel):
    def __init__(self): super().__init__(); self.query=''
    def search(self,q): self.query=q.casefold(); self.invalidateFilter()
    def filterAcceptsRow(self,r,p): return any(self.query in display(v).casefold() for v in self.sourceModel().rows[r].values())
    def lessThan(self,a,b):
        m=self.sourceModel(); f=m.fields[a.column()]; return sortkey(m.rows[a.row()].get(f),f)<sortkey(m.rows[b.row()].get(f),f)

class DeviceDelegate(W.QStyledItemDelegate):
    def createEditor(self,p,o,i):
        e=ArrowComboBox(p); e.addItems(OPTIONS); e.activated.connect(lambda _:self.commitData.emit(e)); return e
    def setEditorData(self,e,i): e.setCurrentText(i.data(Qt.ItemDataRole.EditRole))
    def setModelData(self,e,m,i): m.setData(i,e.currentText())

class AddressDelegate(W.QStyledItemDelegate):
    def createEditor(self,p,o,i):
        e=W.QPlainTextEdit(p); e.setTabChangesFocus(True); return e
    def setEditorData(self,e,i): e.setPlainText(i.data(Qt.ItemDataRole.EditRole)); e.selectAll()
    def setModelData(self,e,m,i): m.setData(i,e.toPlainText())
    def eventFilter(self,e,event):
        if event.type()==C.QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:return False
            self.commitData.emit(e); self.closeEditor.emit(e); return True
        return super().eventFilter(e,event)
    def updateEditorGeometry(self,e,o,i):
        rect=C.QRect(o.rect); rect.setHeight(max(rect.height(),85)); e.setGeometry(rect)

class Grid(W.QWidget):
    def __init__(self,rows,fields,editable=False):
        super().__init__(); self.model=Model(rows,fields,editable); self.proxy=Proxy(); self.proxy.setSourceModel(self.model)
        self.table=W.QTableView(); self.table.setModel(self.proxy); self.table.setAlternatingRowColors(True); self.table.setSortingEnabled(True); self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection); self.table.verticalHeader().hide(); self.table.horizontalHeader().setStretchLastSection(True); self.table.verticalHeader().setDefaultSectionSize(42); self.table.setShowGrid(False); self.table.horizontalHeader().setMinimumHeight(40); self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.table.customContextMenuRequested.connect(self.context); self.table.clicked.connect(self.clicked)
        G.QShortcut(G.QKeySequence.StandardKey.Copy,self.table,activated=self.copy_rows)
        layout=W.QVBoxLayout(self); layout.setContentsMargins(0,0,0,0); layout.setSpacing(2)
        for j,f in enumerate(fields): self.table.setColumnWidth(j,76 if f=='selected' else 320 if f in ('shippingAddress','userPrincipalName','userPrincipal') else 220 if f=='device' else 180)
        if editable:
            self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.AllEditTriggers)
            self.table.setItemDelegateForColumn(fields.index('device'),DeviceDelegate(self.table)); self.table.setItemDelegateForColumn(fields.index('shippingAddress'),AddressDelegate(self.table))
            self.bulk=W.QWidget(); self.bulk.setFixedHeight(44); layout.addWidget(self.bulk)
            self.check=W.QCheckBox(self.bulk); self.address=W.QLineEdit(self.bulk); self.address.setPlaceholderText('Bulk shipping address'); self.device=ArrowComboBox(self.bulk); self.device.addItems(['Bulk device',*OPTIONS]); self.check.clicked.connect(self.toggle); self.address.returnPressed.connect(lambda:self.apply('shippingAddress',self.address.text())); self.device.activated.connect(lambda i:self.apply('device',self.device.itemText(i)) if i else None)
            h=self.table.horizontalHeader(); h.sectionResized.connect(self.align); h.geometriesChanged.connect(self.align); self.table.horizontalScrollBar().valueChanged.connect(self.align); self.model.changed.connect(self.sync); self.proxy.layoutChanged.connect(self.sync)
            G.QShortcut(G.QKeySequence.StandardKey.Paste,self.table,activated=self.paste)
        layout.addWidget(self.table); C.QTimer.singleShot(0,self.align)
    def resizeEvent(self,e): super().resizeEvent(e); self.align()
    def align(self,*_):
        if not hasattr(self,'bulk'):return
        h=self.table.horizontalHeader()
        for f,w in [('selected',self.check),('shippingAddress',self.address),('device',self.device)]:
            j=self.model.fields.index(f); w.setGeometry(h.sectionViewportPosition(j)+2,2,max(1,h.sectionSize(j)-4),36)
    def visible(self): return [self.proxy.mapToSource(self.proxy.index(i,0)).row() for i in range(self.proxy.rowCount())]
    def search(self,q): self.proxy.search(q); self.sync()
    def sync(self):
        if hasattr(self,'check'):
            ids=self.visible(); self.check.setChecked(bool(ids) and all(self.model.rows[i]['selected'] for i in ids))
    def toggle(self,v):
        for i in self.visible(): self.model.setData(self.model.index(i,0),Qt.CheckState.Checked if v else Qt.CheckState.Unchecked,Qt.ItemDataRole.CheckStateRole)
        self.sync()
    def apply(self,f,v):
        ids=[i for i in self.visible() if self.model.rows[i]['selected']]
        for i in ids:self.model.setData(self.model.index(i,self.model.fields.index(f)),v)
    def clicked(self,i):
        if not self.model.editable:
            v=i.data(Qt.ItemDataRole.UserRole) or ''; u=urlsplit(v)
            if u.scheme in ('http','https') and u.hostname:G.QDesktopServices.openUrl(C.QUrl(v))
    def context(self,p):
        i=self.table.indexAt(p)
        if not i.isValid():return
        menu=W.QMenu(self); menu.addAction('Copy field',lambda:W.QApplication.clipboard().setText(i.data(Qt.ItemDataRole.UserRole) or '')); menu.addAction('Copy selected rows',self.copy_rows); menu.exec(self.table.viewport().mapToGlobal(p))
    def copy_rows(self):
        ids=sorted({i.row() for i in self.table.selectedIndexes()}); W.QApplication.clipboard().setText('\n'.join('\t'.join(self.proxy.index(r,c).data(Qt.ItemDataRole.UserRole) or '' for c in range(self.proxy.columnCount())) for r in ids))
    def paste(self):
        i=self.table.currentIndex()
        if not i.isValid():return
        for dr,line in enumerate(W.QApplication.clipboard().text().splitlines()):
            for dc,v in enumerate(line.split('\t')):
                j=self.proxy.index(i.row()+dr,i.column()+dc)
                if j.isValid():self.proxy.setData(j,v)

class Worker(C.QThread):
    result=C.Signal(object); error=C.Signal(object)
    def __init__(self,fn):super().__init__(); self.fn=fn
    def run(self):
        try:self.result.emit(self.fn())
        except Exception as e:self.error.emit(e)

class App(W.QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle(TITLE); self.resize(1200,800); self.api=None; self.dirty=False; self.worker=None; self.page=''; self.connected=False; self.azure_session=False
        try: logo=Path(__file__).with_name('logo.svg').read_bytes()
        except OSError:logo=PLACEHOLDER_SVG
        self.logo=icon_svg(logo,128)
        if self.logo.isNull():self.logo=icon_svg(PLACEHOLDER_SVG,128)
        self.setWindowIcon(self.logo); self.init_status(); self.settings=C.QSettings('Nitrokey','ConnectorApp'); self.theme=self.settings.value('appearance','System'); self.welcome()
    def appearance(self,theme):
        self.theme=theme; self.settings.setValue('appearance',theme); app=W.QApplication.instance(); dark=theme=='Dark' or (theme=='System' and app.styleHints().colorScheme()==Qt.ColorScheme.Dark)
        # Palette from Nitrokey App 2 docs/style.md; connector-specific layout.
        bg='#0d1117' if dark else '#f6f8fa'; panel='#161b22' if dark else '#ffffff'; fg='#c9d1d9' if dark else '#24292f'; border='#30363d' if dark else '#d0d7de'; alt=bg; muted='#8b949e' if dark else '#57606a'; hover='#21262d' if dark else '#eaeef2'; accent='#ff6b5b' if dark else '#c0392b'; selected='#3d1f1a' if dark else '#fce8e6'
        focus='#768390' if dark else '#6e7781' 
        pal=G.QPalette(); roles=G.QPalette.ColorRole
        for role,col in [(roles.Window,bg),(roles.WindowText,fg),(roles.Base,panel),(roles.AlternateBase,alt),(roles.Text,fg),(roles.Button,panel),(roles.ButtonText,fg),(roles.Highlight,selected),(roles.HighlightedText,fg),(roles.ToolTipBase,panel),(roles.ToolTipText,fg),(roles.PlaceholderText,muted),(roles.Link,'#58a6ff' if dark else '#0969da')]:pal.setColor(role,G.QColor(col))
        app.setPalette(pal)
        app.setStyleSheet(f"""
            QWidget {{ color:{fg}; }}
            QWidget#sidebar {{background:#161b22;border-right:1px solid #30363d;}}
            QWidget#body {{background:{bg};}}
            QLabel#subtitle, QLabel#muted {{color:{muted};}}
            QToolButton#nav {{background:transparent;color:#cdd9e5;border:1px solid transparent;border-radius:8px;padding:6px;}}
            QToolButton#nav:hover {{background:#30252a;border-color:#774039;}}
            QToolButton#nav[active="true"] {{background:#3d1f1a;color:#ff6b5b;border-color:#a93226;}}
            QPushButton {{min-height:22px;padding:8px 16px;border:1px solid {border};border-radius:6px;background:{panel};}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:disabled {{color:{muted};}}
            QPushButton[primary="true"] {{background:#c0392b;color:white;border:1px solid #c0392b;font-weight:600;}}
            QPushButton[primary="true"]:hover {{background:#a93226;}}
            QLineEdit,QComboBox,QPlainTextEdit {{padding:7px 10px;border:1px solid {border};border-radius:6px;background:{panel};selection-background-color:{selected};}}
            QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus {{border-color:{focus};}}
            QComboBox::drop-down {{border:0;width:24px;}}
            QComboBox::down-arrow {{image:none;width:0;height:0;}}
            QCheckBox::indicator {{width:18px;height:18px;}}
            QPushButton[primary="true"]:pressed {{background:#922b21;}}
            QComboBox QAbstractItemView {{background:{panel};border:1px solid {border};selection-background-color:{selected};}}
            QHeaderView::section {{background:{panel};color:{muted};padding:10px;border:0;border-bottom:1px solid {border};font-weight:600;}}
            QTableView {{background:{panel};alternate-background-color:{alt};border:1px solid {border};border-radius:6px;outline:0;selection-background-color:{selected};selection-color:{fg};}}
            QTableView::item {{padding:8px;border:0;}}
            QTableView::item:hover {{background:{hover};}}
            QStatusBar {{background:{panel};color:{muted};border-top:1px solid {border};}}
            QStatusBar::item {{border:0;}}
            QSplitter::handle {{background:{border};height:3px;}}
            QMenu {{background:{panel};border:1px solid {border};padding:5px;}}
            QMenu::item {{padding:7px 20px;}}
            QMenu::item:selected {{background:{selected};}}
        """)
        self.paint_status()
        for name,button in getattr(self,'nav_buttons',[]):
            button.setIcon(nav_icon(name,'#ff6b5b' if button.property('active') else '#cdd9e5'))
    def button(self,text,fn,primary=False,icon=None):
        b=W.QPushButton(text); b.clicked.connect(lambda checked=False:fn()); b.setProperty('primary',primary)
        if icon:b.setIcon(icon); b.setIconSize(C.QSize(32,32))
        return b
    def screen(self,page,title):
        self.page=page; root=W.QWidget(); self.setCentralWidget(root); outer=W.QHBoxLayout(root); outer.setContentsMargins(0,0,0,0); outer.setSpacing(0)
        side=W.QWidget(objectName='sidebar'); side.setFixedWidth(72); sl=W.QVBoxLayout(side); sl.setContentsMargins(8,16,8,12); sl.setSpacing(8)
        logo=W.QLabel(); logo.setPixmap(self.logo.pixmap(48,48)); logo.setAlignment(Qt.AlignmentFlag.AlignCenter); sl.addWidget(logo); sl.addSpacing(18)
        self.nav_buttons=[]
        for label,fn,pages in [('Home',self.menu,('menu',)),('New',self.load_users,('new','confirm')),('Orders',self.load_orders,('orders',))]:
            b=W.QToolButton(objectName='nav'); b.setText(label); b.setToolTip({'Home':'Home','New':'New order','Orders':'View orders'}[label]); b.setIconSize(C.QSize(30,30)); b.setFixedSize(56,56); b.setProperty('active',page in pages); b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly); b.setEnabled(self.connected and page!='result'); b.clicked.connect(lambda _,f=fn:self.navigate(f)); sl.addWidget(b); self.nav_buttons.append((label,b))
        sl.addStretch(); outer.addWidget(side); main=W.QWidget(objectName='body'); outer.addWidget(main,1); layout=W.QVBoxLayout(main); layout.setContentsMargins(28,24,28,20); layout.setSpacing(16)
        top=W.QHBoxLayout(); heading=W.QLabel(title); font=heading.font(); font.setPointSize(20); font.setWeight(G.QFont.Weight.DemiBold); heading.setFont(font); top.addWidget(heading); top.addStretch(); theme=ArrowComboBox(); theme.addItems(['System','Light','Dark']); theme.setMinimumWidth(116); theme.setCurrentText(self.theme); theme.currentTextChanged.connect(self.appearance); top.addWidget(theme); layout.addLayout(top)
        subtitles={'manual':'Please request the Nitrokey Connector URL and Authentication token from your administrator','new':'Select users, enter shipping addresses and assign devices.','orders':'Track pending and completed device orders.','confirm':'Review the selected users before submitting your order.','menu':'Choose what you would like to do.'}
        if page in subtitles: layout.addWidget(W.QLabel(subtitles[page],objectName='subtitle'))
        self.body=W.QVBoxLayout(); self.body.setSpacing(12); layout.addLayout(self.body,1); self.footer=W.QHBoxLayout(); layout.addLayout(self.footer); self.progress=W.QProgressBar(); self.progress.setRange(0,0); self.progress.hide(); layout.addWidget(self.progress); self.normal_status(); self.appearance(self.theme)
    def init_status(self):
        bar=self.statusBar(); bar.setMinimumHeight(46); bar.setSizeGripEnabled(False)
        container=W.QWidget(); layout=W.QHBoxLayout(container); layout.setContentsMargins(12,7,12,7); layout.setSpacing(9)
        self.status_icon=W.QLabel(); self.status_icon.setFixedSize(22,22); layout.addWidget(self.status_icon,0,Qt.AlignmentFlag.AlignTop)
        self.status_label=W.QLabel(); self.status_label.setTextFormat(Qt.TextFormat.PlainText); self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); self.status_label.setWordWrap(True); layout.addWidget(self.status_label,1)
        bar.addWidget(container,1); self.status_error=False
    def set_status(self,text,error=False):
        self.status_error=error; self.status_label.setText(str(text)); self.status_label.setToolTip(str(text)); self.paint_status()
    def paint_status(self):
        dark=self.theme=='Dark' or (self.theme=='System' and W.QApplication.instance().styleHints().colorScheme()==Qt.ColorScheme.Dark)
        color=('#ff6b5b' if dark else '#c80636') if self.status_error else ('#8b949e' if dark else '#57606a')
        self.status_label.setStyleSheet(f'color:{color};')
        self.status_icon.setVisible(self.status_error)
        if self.status_error:
            svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M12 3L22 21H2Z" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/><path d="M12 9v5" stroke="{color}" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="17.5" r="1" fill="{color}"/></svg>'
            self.status_icon.setPixmap(icon_svg(svg,22).pixmap(22,22))
    def normal_status(self):
        self.set_status('Connected · Odoo authenticated' if self.connected else 'Not connected')

    def nav(self,back=None,next=None):
        if back:self.footer.addWidget(self.button('Back',back))
        self.footer.addStretch()
        if next:self.footer.addWidget(self.button(next[0],next[1],True))
    def show_text(self,title,text):self.set_status(f'{title}: {text}',error=True)
    def run(self,label,fn,done,error=None):
        if self.worker and self.worker.isRunning():return
        self.progress.show(); self.set_status(label); self.centralWidget().setEnabled(False); self.worker=Worker(fn)
        def finish():self.worker.wait(); self.centralWidget().setEnabled(True); self.progress.hide(); self.normal_status()
        def ok(v):
            finish()
            try:done(v)
            except Exception as e:self.show_text('Unexpected response',str(e))
        def fail(e):finish(); (error or (lambda x:self.show_text('Operation failed',str(x))))(e)
        self.worker.result.connect(ok); self.worker.error.connect(fail); self.worker.start()
    def navigate(self,fn):
        if self.dirty and not self.ask('Discard unsaved order data?'):return
        self.dirty=False; fn()
    def ask(self,text):return W.QMessageBox.question(self,TITLE,text)==W.QMessageBox.StandardButton.Yes
    def welcome(self):
        self.connected=False; self.azure_session=False; self.api=None; self.screen('welcome','Welcome'); self.body.addStretch()
        brand=W.QWidget(); brand_layout=W.QHBoxLayout(brand)
        brand_layout.setContentsMargins(0,0,0,0); brand_layout.setSpacing(12)
        logo=W.QLabel(); logo.setPixmap(self.logo.pixmap(76,76)); logo.setAlignment(Qt.AlignmentFlag.AlignCenter); brand_layout.addWidget(logo)
        wordmark=W.QLabel(); wordmark.setTextFormat(Qt.TextFormat.RichText)
        wordmark.setText('<span style="font-size:28pt; font-weight:800;">Nitrokey</span><span style="font-size:28pt; font-weight:700; color:#c80636;"> Connector App</span>')
        wordmark.setAlignment(Qt.AlignmentFlag.AlignVCenter); brand_layout.addWidget(wordmark)
        self.body.addWidget(brand,0,Qt.AlignmentFlag.AlignCenter)
        label=W.QLabel('Order, manage and track Nitrokey devices.',objectName='subtitle'); label.setAlignment(Qt.AlignmentFlag.AlignCenter); self.body.addWidget(label)
        self.body.addSpacing(16)
        for text,fn,svg in [('Login with token',self.manual,KEY_SVG),('Login with Azure',self.azure,AZURE_SVG)]:
            b=self.button(text,fn,icon=icon_svg(svg,32)); b.setFixedWidth(300); self.body.addWidget(b,0,Qt.AlignmentFlag.AlignCenter)
        self.body.addStretch(); self.nav(next=('Exit',self.close))
    def manual(self):
        self.screen('manual','Login with token'); self.body.addStretch(); form=W.QFormLayout(); url=W.QLineEdit(); key=W.QLineEdit(); key.setEchoMode(W.QLineEdit.EchoMode.Password); url.setText(os.environ.get("NITROKEY_CONNECTOR_URL", "")); key.setText(os.environ.get("NITROKEY_CONNECTOR_TOKEN", "")); form.addRow('Nitrokey Connector URL',url); form.addRow('Authentication token',key); self.body.addLayout(form); self.body.addStretch(); self.nav(self.welcome,('Next',lambda:self.connect_api(url.text(),key.text())))
    def azure(self):
        def fail(e):
            if isinstance(e,MultipleApps):
                self.show_text('Azure login failed',str(e)); self.centralWidget().setEnabled(False); self.statusBar().setEnabled(True); self.status_label.setToolTip(str(e)+'\nClose the application to exit.')
            else:self.show_text('Azure login failed',str(e))
        self.run('Signing in to Azure…',login_with_azure,lambda v:self.connect_api(*v,via_azure=True),fail)
    def connect_api(self,url,key,via_azure=False):
        try:api=API(url,key)
        except ValueError as e:self.show_text('Invalid credentials',str(e));return
        def work():
            if api.call('/alive').get('status')!='running':raise ApiError('Function App is not running.')
            state=api.call('/loggedin').get('loggedIn')
            if not isinstance(state,bool):raise ApiError('Invalid login state response.')
            return state
        def done(state):self.api=api; self.azure_session=via_azure; self.connected=state; self.menu() if state else self.odoo()
        self.run('Checking connection…',work,done)
    def odoo(self):
        self.screen('odoo','Odoo authentication'); self.body.addStretch(); token=W.QLineEdit(); token.setEchoMode(W.QLineEdit.EchoMode.Password); token.setPlaceholderText('Odoo login token'); self.body.addWidget(token); self.body.addStretch()
        def submit():
            value=token.text(); token.clear()
            if not value.strip():self.show_text('Authentication','Enter a token.');return
            def work():
                self.api.call('/login','POST',data={'token':value})
                if self.api.call('/loggedin').get('loggedIn') is not True:raise ApiError('Odoo login could not be verified.')
            self.run('Authenticating Odoo…',work,lambda _:self.authenticated())
        self.nav(self.welcome,('Next',submit))
    def authenticated(self):self.connected=True; self.menu()
    def menu(self):
        self.dirty=False; self.screen('menu','Choose an operation'); self.body.addStretch()
        operations=[('New order',self.load_users,'New'),('View orders',self.load_orders,'Orders')]
        if self.connected and self.azure_session:operations.append(('Get token',self.get_token,'Token'))
        for text,fn,name in operations:
            b=self.button(text,fn,icon=nav_icon(name,'#c80636')); b.setFixedWidth(300); self.body.addWidget(b,0,Qt.AlignmentFlag.AlignCenter)
        self.body.addStretch(); self.nav(self.welcome,('Exit',self.close))
    def get_token(self):
        if not (self.connected and self.azure_session and self.api):return
        dialog=W.QDialog(self); dialog.setWindowTitle('Get token'); dialog.setModal(True); dialog.setMinimumWidth(720)
        layout=W.QVBoxLayout(dialog); layout.setContentsMargins(24,24,24,20); layout.setSpacing(14)
        header=W.QHBoxLayout(); icon=W.QLabel(); icon.setPixmap(nav_icon('Token','#c80636').pixmap(32,32)); header.addWidget(icon)
        heading=W.QLabel('Nitrokey Connector credentials'); font=heading.font(); font.setPointSize(16); font.setBold(True); heading.setFont(font); header.addWidget(heading,1); layout.addLayout(header)
        url=W.QLineEdit(self.api.url); url.setReadOnly(True); url.setCursorPosition(0)
        token=W.QLineEdit(self.api.key); token.setReadOnly(True); token.setEchoMode(W.QLineEdit.EchoMode.Password); token.setCursorPosition(0)
        def eye_icon(hidden):
            color=dialog.palette().color(G.QPalette.ColorRole.Text).name()
            paths='<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>'
            if hidden:paths+='<path d="M3 3l18 18"/>'
            return icon_svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>',20)
        eye=token.addAction(eye_icon(False),W.QLineEdit.ActionPosition.TrailingPosition); eye.setToolTip('Reveal token')
        def toggle():
            reveal=token.echoMode()==W.QLineEdit.EchoMode.Password
            token.setEchoMode(W.QLineEdit.EchoMode.Normal if reveal else W.QLineEdit.EchoMode.Password)
            eye.setIcon(eye_icon(reveal)); eye.setToolTip('Hide token' if reveal else 'Reveal token')
        eye.triggered.connect(toggle)
        for label,field in [('Nitrokey Connector URL',url),('Authentication token',token)]:
            layout.addWidget(W.QLabel(label)); row=W.QHBoxLayout(); row.addWidget(field,1)
            copy=self.button('Copy',lambda f=field:W.QApplication.clipboard().setText(f.text())); copy.setAutoDefault(False); row.addWidget(copy); layout.addLayout(row)
        docs_url=f"{self.api.url.rstrip('/')}/doc/"
        docs=W.QLabel()
        docs.setObjectName('subtitle')
        docs.setWordWrap(True)
        font=docs.font(); font.setPointSize(10); docs.setFont(font)
        docs.setTextFormat(Qt.TextFormat.RichText)
        docs.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        docs.setOpenExternalLinks(True)
        docs.setText('The API documentations for your new Nitrokey Connector can be found '
                     f'<a href="{escape(docs_url, quote=True)}">here</a>')
        layout.addWidget(docs)
        footer=W.QHBoxLayout(); footer.addStretch(); close=self.button('Close',dialog.accept,True); close.setDefault(True); footer.addWidget(close); layout.addLayout(footer)
        close.setFocus(); dialog.exec(); token.clear(); dialog.deleteLater()
    def load_users(self):
        def done(users):self.users=users; self.rows=[dict(zip(HEADERS,[False,u['userPrincipalName'],u['displayName'],'','Select'])) for u in users]; self.dirty=False; self.new_order()
        self.run('Loading users…',lambda:self.api.call('/users'),done)
    def searchbar(self,buttons=()):
        bar=W.QHBoxLayout(); q=W.QLineEdit(); q.setPlaceholderText('Search…'); q.setClearButtonEnabled(True); bar.addWidget(q,1)
        for text,fn in buttons:bar.addWidget(self.button(text,fn))
        self.body.addLayout(bar); return q
    def new_order(self,query='',sort=None):
        self.screen('new','New order'); self.q=self.searchbar([('Import CSV',self.import_csv),('Export CSV',lambda:self.export(self.grid))]); self.grid=Grid(self.rows,HEADERS,True); self.body.addWidget(self.grid,1); count=W.QLabel(); self.body.addWidget(count)
        def update():count.setText(f'{sum(r["selected"] for r in self.rows)} selected / {len(self.rows)} users')
        def mark():self.dirty=True; update()
        self.grid.model.changed.connect(mark); self.q.textChanged.connect(self.grid.search); self.q.setText(query); update()
        if sort:self.grid.table.sortByColumn(*sort)
        self.nav(lambda:self.navigate(self.menu),('Next',self.confirm))
    def import_csv(self):
        path,_=W.QFileDialog.getOpenFileName(self,'Import CSV','','CSV files (*.csv)')
        if not path:return
        try:rows=import_rows(path,self.users)
        except (OSError,ValueError,csv.Error) as e:self.show_text('CSV validation failed',str(e));return
        if self.dirty and not self.ask('Replace existing spreadsheet data?'):return
        self.rows=rows; self.dirty=True; self.new_order()
    def export(self,grid):
        ids=grid.visible()
        if len(ids)!=len(grid.model.rows):
            ans=W.QMessageBox.question(self,'Export CSV','Export all rows? Yes: all rows. No: visible only.',W.QMessageBox.StandardButton.Yes|W.QMessageBox.StandardButton.No|W.QMessageBox.StandardButton.Cancel)
            if ans==W.QMessageBox.StandardButton.Cancel:return
            if ans==W.QMessageBox.StandardButton.Yes:ids=list(range(len(grid.model.rows)))
        path,_=W.QFileDialog.getSaveFileName(self,'Export CSV','','CSV files (*.csv)')
        if not path:return
        if not path.lower().endswith('.csv'):path+='.csv'
        try:
            with open(path,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f); w.writerow(grid.model.fields); w.writerows([[display(grid.model.rows[i].get(k)) for k in grid.model.fields] for i in ids])
        except OSError as e:self.show_text('Export failed',str(e))
    def confirm(self):
        try:data=payload(self.rows)
        except ValueError as e:self.show_text('Order validation',str(e));return
        from collections import Counter
        counts=Counter(x['device'] for x in data['orders']); query=self.q.text(); h=self.grid.table.horizontalHeader(); sort=(h.sortIndicatorSection(),h.sortIndicatorOrder()); selected=[{f:r[f] for f in HEADERS[1:]} for r in self.rows if r['selected']]
        self.screen('confirm','Confirm order'); self.body.addWidget(W.QLabel(f'{len(selected)} selected users · '+' | '.join(f'{n}: {counts[c]}' for n,c in DEVICES.items() if counts[c]))); q=self.searchbar(); grid=Grid(selected,HEADERS[1:]); self.body.addWidget(grid,1); q.textChanged.connect(grid.search); self.body.addWidget(W.QLabel('Read-only preview. All selected users will be submitted, including hidden rows.')); self.nav(lambda:self.new_order(query,sort),('Confirm order',lambda:self.send_order(data)))
    def send_order(self,data):
        def done(v):
            if v.get('status')!='success':self.show_text('Unexpected response','Verify existing orders before retrying.');return
            self.dirty=False; self.screen('result','Order created'); self.body.addWidget(W.QLabel(f'Order created successfully. {len(data["orders"])} devices ordered.')); self.body.addStretch(); self.footer.addWidget(self.button('Home',self.menu)); self.nav(next=('Finish',self.close))
        self.run('Submitting order…',lambda:self.api.call('/makeorder','POST',json=data),done,lambda e:self.show_text('Order submission failed',f'{e}\nVerify existing orders before retrying; outcome may be unknown.'))
    def load_orders(self):self.run('Loading orders…',self.api.orders,self.view_orders)
    def refresh(self):
        def done(v):
            text='\n\n'.join(f'{k}: {len(v.get(k,[]))}\n'+'\n'.join(v.get(k,[])) for k in ('updated','notupdated','invalid','failed'))
            def loaded(result):
                self.view_orders(result)
                summary='Refresh results: '+ ' · '.join(f'{k}: {len(v.get(k,[]))}' for k in ('updated','notupdated','invalid','failed'))
                errors=result[1]; self.set_status(summary+(' | Some orders could not be loaded: '+ '; '.join(errors) if errors else ''),error=bool(errors or v.get('invalid') or v.get('failed')))
                self.status_label.setToolTip(text+('\n'+ '\n'.join(errors) if errors else ''))
            self.run('Reloading orders…',self.api.orders,loaded)
        self.run('Refreshing orders…',lambda:self.api.call('/refreshorder','POST'),done)
    def view_orders(self,result):
        groups,errors=result; self.screen('orders','View orders'); q=self.searchbar([('Reload',self.load_orders),('Refresh order status',self.refresh)]); pane=W.QSplitter(Qt.Orientation.Vertical); self.body.addWidget(pane,1); grids=[]; fields=ORDER_FIELDS+sorted({k for rows in groups.values() for r in rows for k in r}-set(ORDER_FIELDS)); reverse={v:k for k,v in DEVICES.items()}
        for group in ('pending','completed'):
            rows=groups[group]
            for r in rows:r['device']=reverse.get(r.get('device'),r.get('device',''))
            frame=W.QWidget(); l=W.QVBoxLayout(frame); l.setContentsMargins(0,0,0,0); bar=W.QHBoxLayout(); bar.addWidget(W.QLabel(f'{group.title()} orders ({len(rows)} items)')); bar.addStretch(); grid=Grid(rows,fields); grids.append(grid); bar.addWidget(self.button('Export CSV',lambda g=grid:self.export(g))); l.addLayout(bar); l.addWidget(grid); pane.addWidget(frame)
        q.textChanged.connect(lambda s:[g.search(s) for g in grids]); self.nav(self.menu,('Finish',self.close))
        if errors:self.show_text('Some orders could not be loaded','\n'.join(errors))
    def closeEvent(self,e):
        if self.worker and self.worker.isRunning():e.ignore();return
        if self.dirty and not self.ask('Discard unsaved order data?'):e.ignore();return
        e.accept()

def main():
    app=W.QApplication([]); app.setStyle('Fusion'); font=app.font(); font.setPointSize(11); app.setFont(font); window=App(); app.styleHints().colorSchemeChanged.connect(lambda _:window.appearance(window.theme) if window.theme=='System' else None); window.show(); app.exec()


if __name__=='__main__':
    main()