"""Nitrokey Connector App — desktop client. Optional logo.svg beside this file."""
import csv
import hashlib
import queue
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import requests
import tksvg
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource import SubscriptionClient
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
        if not matches: raise LookupError('No matching Nitrokey Function App found.')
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

class Grid(ttk.Frame):
    """Native Tk table with cell editors and stable row identities."""
    def __init__(self,parent,rows,fields,editable=False,changed=lambda:None):
        super().__init__(parent); self.rows=rows; self.fields=fields; self.editable=editable; self.changed=changed; self.visible=[]; self.sort=None; self.query=''; self.editor=None
        self.tree=ttk.Treeview(self,columns=fields,show='headings',selectmode='extended')
        self.tree.grid(row=1,column=0,sticky='nsew'); self.rowconfigure(1,weight=1); self.columnconfigure(0,weight=1)
        sy=ttk.Scrollbar(self,orient='vertical',command=self.tree.yview); sy.grid(row=1,column=1,sticky='ns')
        sx=ttk.Scrollbar(self,orient='horizontal',command=self.tree.xview); sx.grid(row=2,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        self.header_controls=[]
        labels=dict(zip(HEADERS,['Select','User principal','Display name','Shipping address','Device']))
        for f in fields:
            self.tree.heading(f,text=labels.get(f,f),command=lambda f=f:self.sort_by(f))
            self.tree.column(f,width=65 if f=='selected' else 260 if f=='shippingAddress' else 190,minwidth=55,stretch=False)
        self.tree.bind('<ButtonRelease-1>',self.click); self.tree.bind('<Button-3>',self.context_menu); self.tree.bind('<Control-Button-1>',self.context_menu) if self.tk.call('tk','windowingsystem')=='aqua' else None; self.tree.bind('<Control-c>',self.copy); self.tree.bind('<Control-v>',self.paste); self.tree.bind('<Return>',self.keyboard_edit)
        if editable:
            self.header=ttk.Frame(self,height=32); self.header.grid(row=0,column=0,sticky='ew'); self.header.grid_propagate(False)
            self.allvar=tk.BooleanVar(); self.allbox=ttk.Checkbutton(self.header,variable=self.allvar,command=self.toggle_all)
            self.addressvar=tk.StringVar(value='Bulk shipping address')
            self.address_placeholder=True
            address=ttk.Entry(self.header,textvariable=self.addressvar,foreground='gray')
            def address_focus_in(event):
                if self.address_placeholder:
                    self.addressvar.set(''); self.address_placeholder=False
                    address.configure(foreground='')
            def address_focus_out(event):
                if not self.addressvar.get():
                    self.address_placeholder=True; self.addressvar.set('Bulk shipping address')
                    address.configure(foreground='gray')
            def address_apply(event):
                if not self.address_placeholder:
                    self.apply_bulk('shippingAddress',self.addressvar.get())
                return 'break'
            address.bind('<FocusIn>',address_focus_in)
            address.bind('<FocusOut>',address_focus_out)
            address.bind('<Return>',address_apply)
            self.devicevar=tk.StringVar(value='Bulk device'); device=ttk.Combobox(self.header,textvariable=self.devicevar,values=OPTIONS,state='readonly'); device.bind('<<ComboboxSelected>>',lambda e:self.apply_bulk('device',self.devicevar.get()))
            self.header_controls=[('selected',self.allbox),('shippingAddress',address),('device',device)]
            self.tree.configure(xscrollcommand=lambda a,b:(sx.set(a,b),self.align_header()),yscrollcommand=lambda a,b:(sy.set(a,b),self.reposition_editor()))
            self.tree.bind('<Configure>',lambda e:self.align_header(),add='+'); self.tree.bind('<ButtonRelease-1>',lambda e:self.align_header(),add='+')
            self.header.bind('<Configure>',lambda e:self.align_header())
        self.render()
    def align_header(self):
        if not self.header_controls:return
        widths=[self.tree.column(f,'width') for f in self.fields]; offset=round(self.tree.xview()[0]*sum(widths))
        for f,w in self.header_controls:
            j=self.fields.index(f); x=sum(widths[:j])-offset
            w.place(x=x+2,y=3,width=max(1,widths[j]-4),height=26)
        self.reposition_editor()
    def toggle_all(self):
        self.finish_editor()
        for i in self.visible:self.rows[i]['selected']=self.allvar.get()
        self.changed(); self.render()
    def apply_bulk(self,f,value):
        self.finish_editor(); targets=[self.rows[i] for i in self.visible if self.rows[i]['selected']]
        if not targets:messagebox.showwarning(TITLE,'Tick at least one visible user first.',parent=self);return
        for r in targets:r[f]=value
        self.changed(); self.render()
    def render(self):
        self.finish_editor()
        self.tree.delete(*self.tree.get_children()); q=self.query.casefold()
        self.visible=[i for i,r in enumerate(self.rows) if not q or any(q in display(v).casefold() for v in r.values())]
        if self.sort:
            f,reverse=self.sort; self.visible.sort(key=lambda i:sortkey(self.rows[i].get(f),f),reverse=reverse)
        for i in self.visible:
            r=self.rows[i]
            vals=[('☑' if r.get(f) else '☐') if f=='selected' else display(r.get(f)).replace('\r\n',' ').replace('\r',' ').replace('\n',' ') for f in self.fields]
            self.tree.insert('', 'end',iid=str(i),values=vals)
        if self.editable:self.allvar.set(bool(self.visible) and all(self.rows[i]['selected'] for i in self.visible))
    def filter(self,q): self.query=q; self.render()
    def sort_by(self,f): self.sort=(f,not self.sort[1] if self.sort and self.sort[0]==f else False); self.render()
    def cell(self,e):
        i=self.tree.identify_row(e.y); c=self.tree.identify_column(e.x)
        return (int(i),self.fields[int(c[1:])-1]) if i and c and c!='#0' else (None,None)
    def click(self,e):
        i,f=self.cell(e)
        if i is None:return
        if 'disabled' in self.tree.state():return
        if self.editable and f=='selected': self.rows[i][f]=not self.rows[i][f]; self.changed(); self.render()
        elif self.editable and f in ('shippingAddress','device'): self.edit_cell(i,f)
        elif not self.editable:
            v=display(self.rows[i].get(f)); u=urlsplit(v)
            if u.scheme in ('http','https') and u.hostname: webbrowser.open(v)
    def context_menu(self,e):
        i,f=self.cell(e)
        if i is None or 'disabled' in self.tree.state():return 'break'
        self.finish_editor()
        if str(i) not in self.tree.selection():self.tree.selection_set(str(i))
        self.tree.focus(str(i))
        menu=tk.Menu(self.tree,tearoff=False)
        menu.add_command(label='Copy field',command=lambda:self.copy_field(i,f))
        menu.add_command(label='Copy selected rows',command=self.copy)
        try:menu.tk_popup(e.x_root,e.y_root)
        finally:menu.grab_release()
        return 'break'
    def copy_field(self,i,f):
        self.clipboard_clear(); self.clipboard_append(display(self.rows[i].get(f)))
    def keyboard_edit(self,e):
        if self.editable and self.tree.focus(): self.edit_cell(int(self.tree.focus()),'shippingAddress')
    def edit_cell(self,i,f):
        if 'disabled' in self.tree.state():return
        if not self.editable:return
        if f not in ('shippingAddress','device'):return
        self.finish_editor()
        self.tree.see(str(i)); self.tree.update_idletasks()
        self.edit_target=(i,f)
        if f=='shippingAddress':
            w=tk.Text(self.tree,wrap='word',height=3,undo=True); w.insert('1.0',self.rows[i][f]); w.bind('<Return>',lambda e:(self.finish_editor(), 'break')[1]); w.bind('<Shift-Return>',lambda e:None)
        else:
            self.edit_var=tk.StringVar(value=self.rows[i][f]); w=ttk.Combobox(self.tree,textvariable=self.edit_var,values=OPTIONS,state='readonly'); w.bind('<<ComboboxSelected>>',lambda e:self.finish_editor())
        self.editor=w; w.bind('<Escape>',lambda e:self.finish_editor(False)); w.bind('<FocusOut>',lambda e:self.after_idle(self.check_editor_focus)); self.reposition_editor(); w.focus_set()
    def check_editor_focus(self):
        if not self.editor:return
        try:
            focus=self.tk.call('focus')
            if str(focus).startswith(str(self.editor)):return
        except tk.TclError:return
        self.finish_editor()
    def reposition_editor(self):
        if not self.editor:return
        i,f=self.edit_target; box=self.tree.bbox(str(i),f)
        if not box:self.finish_editor();return
        x,y,w,h=box
        self.editor.place(x=x,y=y,width=w,height=max(h,65) if f=='shippingAddress' else h)
    def finish_editor(self,save=True):
        if not self.editor:return
        w=self.editor; i,f=self.edit_target; self.editor=None
        if save:
            value=w.get('1.0','end-1c') if f=='shippingAddress' else self.edit_var.get()
            if value!=self.rows[i][f]:
                self.rows[i][f]=value; self.changed()
                if self.tree.exists(str(i)):self.tree.set(str(i),f,display(value).replace('\r\n',' ').replace('\r',' ').replace('\n',' '))
        w.destroy()
    def copy(self,e=None):
        import io
        s=io.StringIO(); w=csv.writer(s,delimiter='\t'); w.writerows([[display(self.rows[int(i)].get(f)) for f in self.fields] for i in self.tree.selection()]); self.clipboard_clear(); self.clipboard_append(s.getvalue()); return 'break'
    def paste(self,e=None):
        if not self.editable or 'disabled' in self.tree.state():return 'break'
        ids=self.tree.selection()
        if not ids:return 'break'
        try: value=self.clipboard_get()
        except tk.TclError:return 'break'
        if messagebox.askyesno('Paste address','Paste clipboard as shipping address for selected table rows?',parent=self):
            for i in ids:self.rows[int(i)]['shippingAddress']=value
            self.changed(); self.render()
        return 'break'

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


def load_svg_logo(path, size, master):
    """Load a square SVG directly through TkSVG."""
    return tksvg.SvgImage(master=master, file=str(path),
                          format=f"svg -scaletowidth {size}")


def embedded_svg(data, size, master):
    return tksvg.SvgImage(master=master, data=data,
                          format=f"svg -scaletowidth {size}")

class App:
    def __init__(self,root):
        self.root=root; root.title(TITLE); root.geometry('1200x800'); root.minsize(780,520); self.api=None; self.busy=False; self.dirty=False; self.queue=queue.Queue(); self.page=''; self.images={}
        try:
            self.images.update({size: load_svg_logo(Path(__file__).with_name('logo.svg'), size, root) for size in (40,128)})
        except (OSError, ValueError, RuntimeError, tk.TclError):
            self.images.update({size: embedded_svg(PLACEHOLDER_SVG, size, root) for size in (40,128)})
        root.iconphoto(True,self.images[40])
        self.images['azure'] = embedded_svg(AZURE_SVG, 32, root)
        self.images['key'] = embedded_svg(KEY_SVG, 32, root)
        self.shell=ttk.Frame(root,padding=20); self.shell.pack(fill='both',expand=True); self.status=tk.StringVar(); ttk.Label(root,textvariable=self.status,padding=8).pack(side='bottom',fill='x'); self.progress=ttk.Progressbar(root,mode='indeterminate'); root.protocol('WM_DELETE_WINDOW',self.close); root.after(80,self.poll); self.welcome()
    def close(self):
        if self.busy: messagebox.showwarning(TITLE,'Please wait for the current operation to finish.'); return
        if self.dirty and not messagebox.askyesno(TITLE,'Discard unsaved order data?'):return
        self.root.destroy()
    def screen(self,page,title=None):
        self.page=page
        for w in self.shell.winfo_children():w.destroy()
        self.status.set('Connected' if self.api else '')
        if title:
            h=ttk.Frame(self.shell); h.pack(fill='x',pady=(0,15)); ttk.Label(h,image=self.images[40]).pack(side='left'); ttk.Label(h,text=TITLE,font=('TkDefaultFont',16,'bold')).pack(side='left',padx=10); ttk.Label(h,text=title,font=('TkDefaultFont',14)).pack(side='right')
        self.body=ttk.Frame(self.shell); self.body.pack(side='top',fill='both',expand=True)
        self.footer=ttk.Frame(self.shell); self.footer.pack(side='bottom',fill='x',pady=(12,0),before=self.body)
    def button(self,parent,text,cmd,**kw):
        b=ttk.Button(parent,text=text,command=cmd,**kw); b.pack(side='left',padx=4,pady=4); return b
    def nav(self,back=None,finish=None):
        if back:self.button(self.footer,'Back',back)
        if finish:ttk.Button(self.footer,text=finish[0],command=finish[1]).pack(side='right',padx=4)
    def run(self,label,work,done,error=None):
        if self.busy:return
        self.busy=True; self.status.set(label); self.progress.pack(side='bottom',fill='x'); self.progress.start(12); self.disabled=[]
        def walk(w):
            for child in w.winfo_children():
                if isinstance(child,(ttk.Button,ttk.Entry,ttk.Combobox,ttk.Treeview)):
                    self.disabled.append((child,child.state())); child.state(['disabled'])
                walk(child)
        walk(self.shell)
        def worker():
            try:self.queue.put((done,work(),None,error))
            except Exception as e:self.queue.put((done,None,e,error))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            done,value,exc,error=self.queue.get_nowait(); self.busy=False; self.progress.stop(); self.progress.pack_forget(); self.status.set('Connected' if self.api else '')
            for w,state in self.disabled:
                if w.winfo_exists():w.state(['!disabled'] if 'disabled' not in state else ['disabled'])
            if exc:
                if error:error(exc)
                else:messagebox.showerror(TITLE,str(exc))
            else:done(value)
        except queue.Empty:pass
        finally:self.root.after(80,self.poll)
    def welcome(self):
        self.api=None; self.screen('welcome'); f=ttk.Frame(self.body); f.place(relx=.5,rely=.45,anchor='center'); ttk.Label(f,image=self.images[128]).pack(pady=15); ttk.Label(f,text=TITLE,font=('TkDefaultFont',24,'bold')).pack(pady=10); ttk.Label(f,text='Order, manage and track Nitrokey devices.').pack(pady=10)
        ttk.Button(f,text='Login with token',image=self.images['key'],compound='left',command=self.manual,width=30).pack(pady=6); ttk.Button(f,text='Login with Azure',image=self.images['azure'],compound='left',command=self.azure,width=30).pack(pady=6); self.nav(finish=('Exit',self.close))
    def manual(self):
        self.screen('manual','Function authentication'); f=ttk.Frame(self.body); f.place(relx=.5,rely=.4,anchor='center'); url=tk.StringVar(); key=tk.StringVar()
        for label,var,mask in [('Function URL',url,''),('Auth token (function key)',key,'*')]:ttk.Label(f,text=label).pack(anchor='w',pady=5); ttk.Entry(f,textvariable=var,show=mask,width=70).pack(pady=5)
        self.nav(self.welcome,('Next',lambda:self.connect(url.get(),key.get())))
    def azure(self):
        def err(e):
            messagebox.showerror(TITLE,str(e))
            if isinstance(e,MultipleApps):self.root.destroy()
        self.run('Signing in to Azure…',login_with_azure,lambda v:self.connect(*v),err)
    def connect(self,url,key):
        try:api=API(url,key)
        except ValueError as e:messagebox.showerror(TITLE,str(e));return
        def work():
            if api.call('/alive').get('status')!='running':raise ApiError('Function App is not running.')
            state=api.call('/loggedin').get('loggedIn')
            if not isinstance(state,bool):raise ApiError('Invalid login state response.')
            return state
        def done(state):self.api=api; self.menu() if state else self.odoo()
        self.run('Checking connection…',work,done)
    def odoo(self):
        self.screen('odoo','Odoo authentication'); f=ttk.Frame(self.body); f.place(relx=.5,rely=.4,anchor='center'); ttk.Label(f,text='Enter the Odoo login token').pack(pady=10); token=tk.StringVar(); ttk.Entry(f,textvariable=token,show='*',width=65).pack()
        def submit():
            value=token.get(); token.set('')
            if not value.strip():messagebox.showerror(TITLE,'Enter a token.');return
            def work():
                self.api.call('/login','POST',data={'token':value})
                if self.api.call('/loggedin').get('loggedIn') is not True:raise ApiError('Odoo login could not be verified.')
            self.run('Authenticating Odoo…',work,lambda _:self.menu())
        self.nav(self.welcome,('Next',submit))
    def menu(self):
        self.dirty=False; self.screen('menu','Choose an operation'); f=ttk.Frame(self.body); f.place(relx=.5,rely=.45,anchor='center')
        for title,desc,cmd in [('New order','Create device orders for users.',self.load_users),('View orders','Browse pending and completed orders.',self.load_orders)]:
            ttk.Button(f,text=title,command=cmd,width=42).pack(pady=(12,3)); ttk.Label(f,text=desc).pack()
        self.nav(self.welcome,('Exit',self.close))
    def refresh(self):
        def done(v):
            text='\n\n'.join(f'{k}: {len(v.get(k,[]))}\n'+'\n'.join(v.get(k,[])) for k in ('updated','notupdated','invalid','failed')); self.show_text('Refresh results',text,self.load_orders if self.page=='orders' else None)
        self.run('Refreshing pending orders…',lambda:self.api.call('/refreshorder','POST'),done)
    def show_text(self,title,text,on_close=None):
        # Inline details panel; keep the current wizard page and its data intact.
        if hasattr(self,'details') and self.details.winfo_exists():self.details.destroy()
        self.details=ttk.LabelFrame(self.body,text=title,padding=8)
        self.details.pack(side='bottom',fill='x',before=self.body.winfo_children()[0]) if len(self.body.winfo_children())>1 else self.details.pack(side='bottom',fill='x')
        t=tk.Text(self.details,wrap='word',height=8); scroll=ttk.Scrollbar(self.details,command=t.yview)
        t.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.insert('1.0',text); t.configure(state='disabled')
        def dismiss():
            self.details.destroy()
            if on_close:on_close()
        ttk.Button(self.details,text='Dismiss',command=dismiss).pack(anchor='e',pady=4)
    def load_users(self):
        def done(users):
            self.users=users; self.rows=[dict(zip(HEADERS,[False,u['userPrincipalName'],u['displayName'],'','Select'])) for u in users]; self.dirty=False; self.new_order()
        self.run('Loading users…',lambda:self.api.call('/users'),done)
    def mark(self):self.dirty=True; self.count()
    def count(self):
        if hasattr(self,'countvar'):self.countvar.set(f'{sum(r["selected"] for r in self.rows)} selected / {len(self.rows)} users')
    def new_order(self):
        self.screen('new','New order'); bar=ttk.Frame(self.body); bar.pack(fill='x'); q=tk.StringVar(); self.order_search=q; ttk.Label(bar,text='Search:').pack(side='left'); ttk.Entry(bar,textvariable=q,width=30).pack(side='left',padx=5)
        self.button(bar,'Import CSV',self.import_csv); self.button(bar,'Export CSV',lambda:self.export(self.grid))
        ttk.Label(self.body,text='Click cells to edit. Enter saves address; Shift+Enter adds a line. Header checkbox selects visible users; header address (Enter) and device apply only to visible checked users.').pack(anchor='w',pady=5)
        self.grid=Grid(self.body,self.rows,HEADERS,True,self.mark); self.grid.pack(fill='both',expand=True); q.trace_add('write',lambda *_:self.grid.filter(q.get())); self.countvar=tk.StringVar(); ttk.Label(self.body,textvariable=self.countvar).pack(anchor='w'); self.count(); self.nav(self.back_order,('Next',self.submit))
    def back_order(self):
        self.grid.finish_editor()
        if not self.dirty or messagebox.askyesno(TITLE,'Discard unsaved order data?'):self.menu()
    def import_csv(self):
        self.grid.finish_editor()
        path=filedialog.askopenfilename(filetypes=[('CSV files','*.csv'),('All files','*')]);
        if not path:return
        try:rows=import_rows(path,self.users)
        except (OSError,ValueError,csv.Error) as e:self.show_text('CSV validation failed',str(e));return
        if self.dirty and not messagebox.askyesno(TITLE,'Replace existing spreadsheet data?'):return
        self.rows=rows; self.dirty=True; self.new_order()
    def export(self,grid):
        grid.finish_editor()
        indices=grid.visible
        if len(indices)!=len(grid.rows):
            answer=messagebox.askyesnocancel('Export CSV','Export all rows?\nYes: all rows. No: visible rows only.')
            if answer is None:return
            if answer:indices=list(range(len(grid.rows)))
        path=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV files','*.csv')]);
        if not path:return
        try:
            with open(path,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f); w.writerow(grid.fields); w.writerows([[display(grid.rows[i].get(k)) for k in grid.fields] for i in indices])
        except OSError as e:messagebox.showerror(TITLE,str(e))
    def submit(self):
        self.grid.finish_editor()
        try:data=payload(self.rows)
        except ValueError as e:self.show_text('Order validation',str(e));return
        from collections import Counter
        counts=Counter(x['device'] for x in data['orders'])
        summary='  |  '.join(f'{name}: {counts[code]}' for name,code in DEVICES.items() if counts[code])
        selected=[{f:r[f] for f in HEADERS[1:]} for r in self.rows if r['selected']]
        previous_query=self.grid.query; previous_sort=self.grid.sort
        self.screen('confirm','Confirm order')
        ttk.Label(self.body,text=f'Review your order — {len(selected)} selected users',font=('TkDefaultFont',14,'bold')).pack(anchor='w',pady=(0,5))
        ttk.Label(self.body,text=summary).pack(anchor='w',pady=(0,8))
        bar=ttk.Frame(self.body); bar.pack(fill='x',pady=(0,5))
        q=tk.StringVar(); ttk.Label(bar,text='Search:').pack(side='left'); ttk.Entry(bar,textvariable=q,width=32).pack(side='left',padx=5)
        visible_count=tk.StringVar()
        ttk.Label(bar,textvariable=visible_count).pack(side='right')
        review=Grid(self.body,selected,HEADERS[1:],editable=False); review.pack(fill='both',expand=True)
        def filter_review(*_):
            review.filter(q.get()); visible_count.set(f'{len(review.visible)} of {len(selected)} users shown')
        q.trace_add('write',filter_review); filter_review()
        ttk.Label(self.body,text='Read-only preview. Confirm order submits all users in this order, including rows hidden by search.').pack(anchor='w',pady=8)
        def back():
            self.new_order(); self.grid.sort=previous_sort; self.order_search.set(previous_query); self.grid.render()
        self.nav(back,('Confirm order',lambda:self.send_order(data)))
    def send_order(self,data):
        def done(v):
            if v.get('status')!='success':messagebox.showerror(TITLE,'Unexpected response. Verify orders before retrying.');return
            self.dirty=False; self.screen('result','Order created'); ttk.Label(self.body,text='Order created successfully',font=('TkDefaultFont',22,'bold')).pack(pady=60); ttk.Label(self.body,text=f'{len(data["orders"])} devices ordered.').pack(); self.nav(finish=('Finish',self.close))
        self.run('Submitting order…',lambda:self.api.call('/makeorder','POST',json=data),done,lambda e:messagebox.showerror('Order submission failed',f'{e}\n\nVerify existing orders before retrying; the outcome may be unknown.'))
    def load_orders(self):self.run('Loading orders…',self.api.orders,self.view_orders)
    def view_orders(self,result):
        groups,errors=result; self.screen('orders','View orders'); bar=ttk.Frame(self.body); bar.pack(fill='x'); q=tk.StringVar(); ttk.Label(bar,text='Search:').pack(side='left'); ttk.Entry(bar,textvariable=q,width=32).pack(side='left'); self.button(bar,'Reload',self.load_orders); self.button(bar,'Refresh order status',self.refresh)
        pane=ttk.Panedwindow(self.body,orient='vertical'); pane.pack(fill='both',expand=True); grids=[]; fields=ORDER_FIELDS+sorted({k for rows in groups.values() for r in rows for k in r}-set(ORDER_FIELDS)); reverse={v:k for k,v in DEVICES.items()}
        for group in ('pending','completed'):
            rows=groups[group]
            for r in rows:r['device']=reverse.get(r.get('device'),r.get('device',''))
            frame=ttk.Frame(pane); pane.add(frame,weight=1); h=ttk.Frame(frame); h.pack(fill='x'); ttk.Label(h,text=f'{group.title()} orders ({len(rows)} items)',font=('TkDefaultFont',12,'bold')).pack(side='left'); grid=Grid(frame,rows,fields); grids.append(grid); self.button(h,'Export CSV',lambda g=grid:self.export(g)); grid.pack(fill='both',expand=True)
        q.trace_add('write',lambda *_:[g.filter(q.get()) for g in grids]); self.nav(self.menu,('Finish',self.close))
        if errors:self.show_text('Some orders could not be loaded','\n'.join(errors))

if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
