using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing.Imaging;
using System.Drawing;
using System.IO;
using System.Net.Sockets;
using System.Net;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Text;
using System.Threading.Tasks;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Security.Cryptography;
using System.Globalization;

public sealed class ViceCamRestrictedRelay : IDisposable {
    sealed class Conn {
        public TcpClient Client;
        public Process Process;
        public int Port;
    }
    readonly string ssh, args;
    readonly object gate=new object();
    readonly List<TcpListener> listeners=new List<TcpListener>();
    readonly List<Conn> active=new List<Conn>();
    readonly List<Thread> acceptors=new List<Thread>();
    bool closed;
    long sent,received,started,failed;
    int lastExit=int.MinValue;
    public string Statistics(){
        return "Connections="+Interlocked.Read(ref started)+";BytesToSSH="+Interlocked.Read(ref sent)+";BytesFromSSH="+Interlocked.Read(ref received)+";Failures="+Interlocked.Read(ref failed)+";LastSSHExit="+Interlocked.CompareExchange(ref lastExit,0,0);
    }
    public ViceCamRestrictedRelay(string executable,string arguments,int[] ports) {
        ssh=executable; args=arguments;
        try {
            foreach(int port in ports) {
                var listener=new TcpListener(IPAddress.Loopback,port);
                listener.ExclusiveAddressUse=true;
                listener.Start(16); listeners.Add(listener);
                int p=port; TcpListener l=listener;
                var thread=new Thread(delegate(){Accept(l,p);});thread.IsBackground=true;
                acceptors.Add(thread);thread.Start();
            }
        } catch {Dispose();throw;}
    }
    void Accept(TcpListener listener,int port) {
        while(true) {
            TcpClient client;
            try{client=listener.AcceptTcpClient();}catch{return;}
            lock(gate) {
                if(closed || active.Count>=24){client.Close();if(closed)return;continue;}
                var conn=new Conn{Client=client,Port=port};
                try {
                    client.NoDelay=true;
                    var psi=new ProcessStartInfo(ssh,args+" vicecam-relay-v1-"+port);
                    psi.UseShellExecute=false;psi.CreateNoWindow=true;
                    psi.RedirectStandardInput=true;psi.RedirectStandardOutput=true;psi.RedirectStandardError=true;
                    conn.Process=Process.Start(psi);
                    conn.Process.ErrorDataReceived+=delegate(object sender,DataReceivedEventArgs e){};
                    conn.Process.BeginErrorReadLine();
                    Interlocked.Increment(ref started);
                    active.Add(conn);
                    var worker=new Thread(delegate(){Pump(conn);});worker.IsBackground=true;worker.Start();
                }catch{Interlocked.Increment(ref failed);active.Remove(conn);Close(conn);if(conn.Process!=null)conn.Process.Dispose();}
            }
        }
    }
    async Task Transfer(Stream source,Stream target,bool toSsh){
        byte[] buffer=new byte[65536];
        while(true){
            int n=await source.ReadAsync(buffer,0,buffer.Length).ConfigureAwait(false);
            if(n==0)return;
            await target.WriteAsync(buffer,0,n).ConfigureAwait(false);
            // Process stdin is buffered on Windows. Do not await more HTTP data before flushing.
            if(toSsh){await target.FlushAsync().ConfigureAwait(false);Interlocked.Add(ref sent,n);}
            else{Interlocked.Add(ref received,n);}
        }
    }
    void Pump(Conn conn) {
        Task a=null,b=null;
        try {
            NetworkStream net=conn.Client.GetStream();
            a=Transfer(net,conn.Process.StandardInput.BaseStream,true);
            b=Transfer(conn.Process.StandardOutput.BaseStream,net,false);
            Task.WaitAny(a,b);
            if(a.IsFaulted || b.IsFaulted)Interlocked.Increment(ref failed);
        }catch{Interlocked.Increment(ref failed);}finally{
            try{if(conn.Process.HasExited)Interlocked.Exchange(ref lastExit,conn.Process.ExitCode);}catch{}
            lock(gate){active.Remove(conn);Close(conn);}
            try{if(a!=null && b!=null)Task.WaitAll(new Task[]{a,b},1000);}catch{}
            if(a!=null && a.IsFaulted){var ignored=a.Exception;}
            if(b!=null && b.IsFaulted){var ignored=b.Exception;}
            try{conn.Process.Dispose();}catch{}
        }
    }
    static void Close(Conn c){
        try{c.Client.Close();}catch{}
        try{if(c.Process!=null&&!c.Process.HasExited)c.Process.Kill();}catch{}
    }
    public void Dispose(){
        lock(gate){
            if(closed)return;closed=true;
            foreach(var l in listeners)try{l.Stop();}catch{}
            foreach(var c in active)Close(c);
        }
        foreach(var t in acceptors)try{t.Join(500);}catch{}
    }
}

public sealed class ViceCam30D : Form {
    const int W=352,H=288,N=W*H*3;
    sealed class Channel {
        public string Name;
        public string SessionToken="", Message="Desconectada";
        public Button Toggle;
        public Button QualityButton;
        public string Quality="SD", ActiveQuality="SD";
        public int Width=W, Height=H;
        public int FrameBytes {get{return Width*Height*3;}}
        public bool RequestedStop;
        public bool AuthRejected;
        public long StartedTicks, FinishedTicks, FirstFrameTicks;
        public string ServerResult="", ServerError="";
        public int Sessions;
        // These lifecycle fields are owned by the UI thread.
        public bool Desired, EndHandled=true, Blanked=true;
        public long RetryAt, TotalFrames;
        public int FailureStreak, Retries, Renewals;
        public string LastFailure="";
        public bool ServerValidated, ServerCompleted;
        public readonly List<Dictionary<string,object>> History=new List<Dictionary<string,object>>();
        public Process P;
        public Thread Worker;
        public readonly object Gate=new object();
        public byte[] Latest=new byte[N];
        public long Count, Drawn, LastFrameTicks;
        public int Errors;
        public readonly List<string> ErrorText=new List<string>();
        public volatile bool Ended=true;
        public int ExitCode=-1;
        public PictureBox Picture;
        public Panel Tile;
        public Label Status;
        public int Rotation;
        public Bitmap Image=new Bitmap(W,H,PixelFormat.Format24bppRgb);
    }
    readonly Channel[] channels=new Channel[5];
    readonly TableLayoutPanel grid=new TableLayoutPanel();
    Channel focused;
    int focusChanges, prefsSaves;
    bool prefsLoaded;
    readonly string prefsPath=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ViceCam","rotation.txt");
    readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer();
    readonly string ffmpeg,controlKey,nvrPassword,tapoUser;
    readonly int nvrSeconds;
    readonly int cloudSeconds;
    readonly bool hdAvailable;
    readonly int hdLimit;
    int SessionSeconds(Channel c){return c.Name=="CLOUDEDGE"?cloudSeconds:c.Name=="TAPO"||c.Quality=="HD"?120:nvrSeconds;}
    string tapoPassword;
    readonly JavaScriptSerializer json=new JavaScriptSerializer();
    volatile bool stopping;
    public ViceCam30D(string ff,string key,string np,string tu,string tp,int ns,bool hd,int maxHd,int cloudDuration) {
        cloudSeconds=cloudDuration==120?120:30;
        hdAvailable=hd;hdLimit=Math.Max(1,Math.Min(2,maxHd));
        nvrSeconds=ns;
        ffmpeg=ff;controlKey=key;nvrPassword=np;tapoUser=tu;tapoPassword=tp;
        Text="ViceCam Windows 0.2.5 - HD/SD + Historial (public review)";
        Size=new Size(1300,790);MinimumSize=new Size(900,490);
        StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.FromArgb(22,27,34);ForeColor=Color.White;
        grid.Dock=DockStyle.Fill;
        grid.ColumnCount=3;grid.RowCount=2;
        for(int i=0;i<3;i++)grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100f/3));
        grid.RowStyles.Add(new RowStyle(SizeType.Percent,50));grid.RowStyles.Add(new RowStyle(SizeType.Percent,50));
        string[] names={"NVR1","NVR2","NVR3","NVR4","TAPO"};
        for(int i=0;i<5;i++) {
            var c=new Channel();c.Name=names[i];channels[i]=c;c.Rotation=0;
            var panel=new Panel();c.Tile=panel;panel.Dock=DockStyle.Fill;panel.Margin=new Padding(5);panel.BackColor=Color.FromArgb(35,42,52);
            c.Status=new Label();c.Status.Dock=DockStyle.Fill;c.Status.ForeColor=Color.White;c.Status.TextAlign=ContentAlignment.MiddleLeft;c.Status.AutoEllipsis=true;
            c.Picture=new PictureBox();c.Picture.Dock=DockStyle.Fill;c.Picture.BackColor=Color.Black;c.Picture.SizeMode=PictureBoxSizeMode.Zoom;c.Picture.Image=null;
            var head=new Panel();head.Dock=DockStyle.Top;head.Height=30;
            var controls=new Panel();controls.Dock=DockStyle.Bottom;controls.Height=32;
            var rotate=new Button();rotate.Dock=DockStyle.Right;rotate.Width=105;rotate.Text="Girar 90°";rotate.ForeColor=Color.White;rotate.FlatStyle=FlatStyle.Flat;
            c.Toggle=new Button();c.Toggle.Dock=DockStyle.Fill;c.Toggle.ForeColor=Color.White;c.Toggle.FlatStyle=FlatStyle.Flat;
            c.Toggle.Text=i==5?("Activar ("+cloudSeconds+" s)"):"Activar directo";c.Toggle.Enabled=true;
            c.Toggle.Click+=delegate {
                if(c.Desired||!c.Ended)StopChannel(c);
                else StartRequested(c);
            };
            rotate.Click+=delegate { c.Rotation=(c.Rotation+90)%360;if(!c.Blanked)Present(c); SavePreferences(); };
            c.Picture.DoubleClick+=delegate { ToggleFocus(c); };
            c.Status.DoubleClick+=delegate { ToggleFocus(c); };
            head.Controls.Add(c.Status);controls.Controls.Add(c.Toggle);controls.Controls.Add(rotate);
            if(i!=5){
                c.QualityButton=new Button();c.QualityButton.Dock=DockStyle.Right;c.QualityButton.Width=82;c.QualityButton.ForeColor=Color.White;c.QualityButton.FlatStyle=FlatStyle.Flat;c.QualityButton.Text="SD";
                c.QualityButton.Enabled=hdAvailable;
                c.QualityButton.Click+=delegate {
                    if(!c.Ended||c.Desired||(c.Worker!=null&&c.Worker.IsAlive))return;
                    if(c.Quality=="SD"&&c.Name!="NVR1"&&c.Name!="TAPO"&&MessageBox.Show(this,"¿Activar calidad HD?","ViceCam",MessageBoxButtons.YesNo)!=DialogResult.Yes)return;
                    c.Quality=c.Quality=="SD"?"HD":"SD";c.QualityButton.Text=c.Quality;
                };
                controls.Controls.Add(c.QualityButton);
            }
            panel.Controls.Add(c.Picture);panel.Controls.Add(head);panel.Controls.Add(controls);grid.Controls.Add(panel,i%3,i/3);
        }
        Controls.Add(grid);
        var tools=new FlowLayoutPanel();tools.Dock=DockStyle.Top;tools.Height=38;tools.BackColor=Color.FromArgb(35,42,52);tools.WrapContents=false;
        var start=new Button();start.Text="Activar NVR + Tapo";start.AutoSize=true;start.FlatStyle=FlatStyle.Flat;start.ForeColor=Color.White;
        start.Click+=delegate {foreach(Channel c in channels)if(c.Name!="CLOUDEDGE"&&!c.Desired&&c.Ended)StartRequested(c);};
        var stop=new Button();stop.Text="Detener todas";stop.AutoSize=true;stop.FlatStyle=FlatStyle.Flat;stop.ForeColor=Color.White;
        stop.Click+=delegate {foreach(Channel c in channels)if(c.Desired||!c.Ended)StopChannel(c);};
        var back=new Button();back.Text="Vista 3 x 2";back.AutoSize=true;back.FlatStyle=FlatStyle.Flat;back.ForeColor=Color.White;back.Click+=delegate {RestoreGrid();};
        var hint=new Label();hint.AutoSize=true;hint.Padding=new Padding(8,8,0,0);hint.Text="Doble clic: ampliar | Esc: volver";
        var hist=new Button();hist.Text="Historial NVR";hist.AutoSize=true;hist.FlatStyle=FlatStyle.Flat;hist.ForeColor=Color.White;hist.Click+=delegate{using(var form=new ViceCamHistoryForm(ffmpeg,nvrPassword)){form.ShowDialog(this);}};
        tools.Controls.AddRange(new Control[]{start,stop,back,hist,hint});Controls.Add(tools);tools.BringToFront();
        KeyPreview=true;KeyDown+=delegate(object sender,KeyEventArgs e){if(e.KeyCode==Keys.Escape&&focused!=null){RestoreGrid();e.Handled=true;e.SuppressKeyPress=true;}};
        LoadPreferences();
        timer.Interval=100;timer.Tick+=delegate { RefreshFrames(); };timer.Start();
        FormClosing+=delegate(object sender,FormClosingEventArgs e) {
            StopAll();
        };
    }
    void ToggleFocus(Channel c){
        if(focused==c){RestoreGrid();return;}
        RestoreGrid();
        grid.SuspendLayout();
        try{
            // All controls remain attached to their channel; no stream restart.
            foreach(Channel ch in channels)grid.Controls.Remove(ch.Tile);
            grid.Controls.Add(c.Tile,0,0);grid.SetColumnSpan(c.Tile,3);grid.SetRowSpan(c.Tile,2);
            c.Tile.BringToFront();focused=c;focusChanges++;
        }finally{grid.ResumeLayout(true);}
    }
    void RestoreGrid(){
        if(focused==null)return;
        grid.SuspendLayout();
        try{
            // Remove and reinsert all tiles to avoid occupied table cells.
            foreach(Channel ch in channels)grid.Controls.Remove(ch.Tile);
            for(int i=0;i<channels.Length;i++){
                var tile=channels[i].Tile;grid.SetColumnSpan(tile,1);grid.SetRowSpan(tile,1);grid.Controls.Add(tile,i%3,i/3);tile.Visible=true;
            }
            focused=null;focusChanges++;
        }finally{grid.ResumeLayout(true);}
    }
    void LoadPreferences(){
        try{
            if(!File.Exists(prefsPath))return;
            if((File.GetAttributes(prefsPath)&FileAttributes.ReparsePoint)!=0||new FileInfo(prefsPath).Length>4096)return;
            foreach(string line in File.ReadAllLines(prefsPath)){
                string[] parts=line.Split('=');int angle;
                if(parts.Length!=2||!Int32.TryParse(parts[1],out angle)||(angle!=0&&angle!=90&&angle!=180&&angle!=270))continue;
                foreach(Channel c in channels)if(c.Name==parts[0])c.Rotation=angle;
            }
            prefsLoaded=true;
        }catch{}
    }
    void SavePreferences(){
        string tmp=null;
        try{
            string dir=Path.GetDirectoryName(prefsPath);Directory.CreateDirectory(dir);
            if((File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0)return;
            if(File.Exists(prefsPath)&&(File.GetAttributes(prefsPath)&FileAttributes.ReparsePoint)!=0)return;
            var lines=new List<string>();foreach(Channel c in channels)lines.Add(c.Name+"="+c.Rotation);
            tmp=prefsPath+"."+Guid.NewGuid().ToString("N")+".tmp";File.WriteAllLines(tmp,lines.ToArray());
            if(File.Exists(prefsPath))File.Replace(tmp,prefsPath,null);else File.Move(tmp,prefsPath);
            prefsSaves++;
        }catch{}finally{if(tmp!=null)try{File.Delete(tmp);}catch{}}
    }
    Dictionary<string,object> RequestSession(Channel c) {
        string password=c.Name=="TAPO"?tapoPassword:nvrPassword;
        bool cloud=c.Name=="CLOUDEDGE";
        if(!cloud&&String.IsNullOrEmpty(password))throw new InvalidOperationException("SIN_CREDENCIALES");
        var req=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:"+(cloud?18771:18764)+"/session");
        req.Proxy=null;req.AllowAutoRedirect=false;req.Method="POST";req.Timeout=6000;req.ReadWriteTimeout=6000;
        req.Headers[HttpRequestHeader.Authorization]="Bearer "+controlKey;req.ContentType="application/json";
        var body=new Dictionary<string,object>();body["channel"]=c.Name;if(!cloud){body["password"]=password;body["username"]=c.Name=="TAPO"?tapoUser:"";}body["seconds"]=SessionSeconds(c);if(!cloud&&hdAvailable)body["quality"]=c.Quality;
        byte[] bytes=Encoding.UTF8.GetBytes(json.Serialize(body));req.ContentLength=bytes.Length;
        try {
            using(var output=req.GetRequestStream())output.Write(bytes,0,bytes.Length);
            using(var response=(HttpWebResponse)req.GetResponse()) {
                if((int)response.StatusCode!=201)throw new InvalidOperationException("RESPUESTA_API_NO_ADMITIDA");
                using(var reader=new StreamReader(response.GetResponseStream()))return json.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
            }
        } catch(WebException e) {
            var response=e.Response as HttpWebResponse;
            if(response!=null){int status=(int)response.StatusCode;response.Dispose();throw new InvalidOperationException(status==409?"Servidor ocupado; espera al cierre de la sesion":"API HTTP "+status);}
            throw new InvalidOperationException("API no disponible");
        } finally {Array.Clear(bytes,0,bytes.Length);}
    }
    void StartRequested(Channel c){
        if(stopping||!c.Ended||(c.Worker!=null&&c.Worker.IsAlive))return;
        HandleEnd(c,Stopwatch.GetTimestamp());
        c.Desired=true;c.FailureStreak=0;c.RetryAt=0;c.RequestedStop=false;
        Activate(c);
    }
    void Activate(Channel c) {
        if(stopping||!c.Desired||!c.Ended||(c.Worker!=null&&c.Worker.IsAlive))return;
        c.Toggle.Enabled=false;
        try {
            if(c.Name=="TAPO" && (c.AuthRejected||String.IsNullOrEmpty(tapoPassword))) {
                string updated=PromptTapo();
                if(String.IsNullOrEmpty(updated)){c.Desired=false;c.Message="Activacion cancelada";return;}
                tapoPassword=updated;c.AuthRejected=false;
            }
            if(c.P!=null){if(!c.P.HasExited)throw new InvalidOperationException("Decodificador cerrandose");c.P.Dispose();c.P=null;}
            if(c.Quality=="HD"){int count=0;foreach(Channel other in channels)if(other!=c&&other.Quality=="HD"&&(other.Desired||!other.Ended))count++;if(count>=hdLimit)throw new InvalidOperationException("LIMITE_HD_SIMULTANEO");}
            c.Message="Solicitando sesion";c.Status.Text=c.Name+" | "+c.Message;c.Status.Refresh();
            var response=RequestSession(c);int port=c.Name=="CLOUDEDGE"?18771:18765+Array.IndexOf(channels,c);
            string path=Convert.ToString(response["path"]);
            if(Convert.ToString(response["channel"])!=c.Name||Convert.ToInt32(response["port"])!=port||!Regex.IsMatch(path,"^/[a-f0-9]{32}/"+c.Name+"$")||Convert.ToInt32(response["seconds"])!=SessionSeconds(c))throw new InvalidOperationException("RESPUESTA_API_NO_ADMITIDA");
            if(c.Name!="CLOUDEDGE"&&hdAvailable&&(!response.ContainsKey("quality")||Convert.ToString(response["quality"])!=c.Quality))throw new InvalidOperationException("CALIDAD_API_NO_CONFIRMADA");
            Blank(c);c.ActiveQuality=c.Quality;
            int width=c.Quality=="HD"?1280:W,height=c.Quality=="HD"?(c.Name=="TAPO"?720:960):H;
            if(c.Width!=width||c.Height!=height){
                c.Image.Dispose();c.Width=width;c.Height=height;c.Image=new Bitmap(width,height,PixelFormat.Format24bppRgb);c.Latest=new byte[c.FrameBytes];
            }
            c.SessionToken=path.Split('/')[1];c.RequestedStop=false;c.Ended=false;c.EndHandled=false;c.ExitCode=-1;c.Sessions++;
            c.RetryAt=0;c.ServerValidated=false;c.ServerCompleted=false;
            c.StartedTicks=Stopwatch.GetTimestamp();c.FinishedTicks=0;c.FirstFrameTicks=0;c.ServerResult="";c.ServerError="";
            lock(c.Gate){c.Count=0;c.Drawn=0;c.LastFrameTicks=0;Array.Clear(c.Latest,0,c.Latest.Length);}
            Blank(c);
            c.Errors=0;lock(c.ErrorText)c.ErrorText.Clear();c.Message=c.Name=="CLOUDEDGE"?"Despertando camara (hasta 145 s)":"Conectando";
            StartChannel(c,port);
        }catch(Exception e){
            c.Message=e is InvalidOperationException?e.Message:"Error al activar";
            c.Desired=false;c.RetryAt=0;c.Ended=true;
        }
        finally{c.Toggle.Enabled=true;}
    }
    string PromptTapo(){
        using(var dialog=new Form()){
            dialog.Text="Cuenta local Tapo";dialog.StartPosition=FormStartPosition.CenterParent;
            dialog.ClientSize=new Size(370,125);dialog.FormBorderStyle=FormBorderStyle.FixedDialog;
            dialog.MaximizeBox=false;dialog.MinimizeBox=false;
            var label=new Label();label.Text="Introduce la contraseña de la cuenta local Tapo:";label.SetBounds(12,10,346,25);
            var input=new TextBox();input.UseSystemPasswordChar=true;input.SetBounds(12,38,346,24);
            var ok=new Button();ok.Text="Aceptar";ok.DialogResult=DialogResult.OK;ok.SetBounds(188,80,80,28);
            var cancel=new Button();cancel.Text="Cancelar";cancel.DialogResult=DialogResult.Cancel;cancel.SetBounds(278,80,80,28);
            dialog.Controls.AddRange(new Control[]{label,input,ok,cancel});dialog.AcceptButton=ok;dialog.CancelButton=cancel;
            string value=dialog.ShowDialog(this)==DialogResult.OK?input.Text:null;input.Clear();return value;
        }
    }
    void StopChannel(Channel c) {
        if(c.Name=="CLOUDEDGE"&&c.Count==0&&!c.Ended&&MessageBox.Show(this,"CloudEdge aún está preparando el vídeo. ¿Cancelar?","CloudEdge",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
        c.Desired=false;c.RetryAt=0;c.RequestedStop=true;c.Message=c.Ended?"Visor detenido":"Cerrando visor";
        Blank(c);
        try{if(c.P!=null&&!c.P.HasExited)c.P.Kill();}catch{}
    }
    void NoteError(Channel c,string msg){
        Interlocked.Increment(ref c.Errors);
        if(msg==null)return;
        if(!String.IsNullOrEmpty(c.SessionToken))msg=msg.Replace(c.SessionToken,"[TOKEN]");
        if(msg.Length>450)msg=msg.Substring(0,450);
        lock(c.ErrorText){if(c.ErrorText.Count>=8)c.ErrorText.RemoveAt(0);c.ErrorText.Add(msg);}
    }
    void StartChannel(Channel c,int port) {
        try {
            var p=new Process();c.P=p;
            p.StartInfo.FileName=ffmpeg;
            p.StartInfo.Arguments="-nostdin -hide_banner -loglevel error -rw_timeout "+(c.Name=="CLOUDEDGE"?"180000000":"65000000")+" -f "+(c.Name=="CLOUDEDGE"?"mpegts":c.Name=="TAPO"?"h264":"flv")+" -threads 1 -i http://127.0.0.1:"+port+"/"+c.SessionToken+"/"+c.Name+" -map 0:v:0 -an -sn -dn -vf scale="+c.Width+":"+c.Height+":force_original_aspect_ratio=decrease,pad="+c.Width+":"+c.Height+":(ow-iw)/2:(oh-ih)/2,settb=1/15,setpts=N -enc_time_base 1:15 -fps_mode passthrough -c:v rawvideo -threads 1 -pix_fmt bgr24 -f rawvideo pipe:1";
            p.StartInfo.UseShellExecute=false;p.StartInfo.CreateNoWindow=true;
            p.StartInfo.RedirectStandardOutput=true;p.StartInfo.RedirectStandardError=true;
            // Avoid inherited HTTP proxies for loopback only; do not change global settings.
            foreach(string k in new string[]{"http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"})p.StartInfo.EnvironmentVariables.Remove(k);
            p.StartInfo.EnvironmentVariables["no_proxy"]="127.0.0.1,localhost";
            p.ErrorDataReceived+=delegate(object sender,DataReceivedEventArgs e){if(e.Data!=null)NoteError(c,e.Data);};
            p.Start();p.BeginErrorReadLine();
            c.Worker=new Thread(delegate(){ReadFrames(c);});c.Worker.IsBackground=true;c.Worker.Start();
        } catch(Exception e) { c.Message="Error decodificador";c.Ended=true;NoteError(c,e.GetType().Name);try{if(c.P!=null&&!c.P.HasExited)c.P.Kill();}catch{} }
    }
    void ReadFrames(Channel c) {
        try {
            Stream s=c.P.StandardOutput.BaseStream;int frameBytes=c.FrameBytes;byte[] b=new byte[frameBytes];
            while(true){
                int pos=0;while(pos<frameBytes){int n=s.Read(b,pos,frameBytes-pos);if(n==0)return;pos+=n;}
                lock(c.Gate){byte[] old=c.Latest;c.Latest=b;b=old;c.Count++;c.LastFrameTicks=Stopwatch.GetTimestamp();if(c.Count==1)c.FirstFrameTicks=c.LastFrameTicks;}
            }
        } catch(Exception e) { NoteError(c,e.GetType().Name+": "+e.Message); }
        finally {
            c.FinishedTicks=Stopwatch.GetTimestamp();
            try {if(c.P.WaitForExit(1000)){c.P.WaitForExit();c.ExitCode=c.P.ExitCode;}} catch{}
            if(!stopping&&!c.RequestedStop&&c.Name!="CLOUDEDGE") ReadServerResult(c);
            c.AuthRejected=c.Name=="TAPO"&&c.ServerError=="RTSP_401_DESCRIBE";
            c.Message=c.RequestedStop?"Visor detenido":c.AuthRejected?"Contraseña Tapo rechazada; pulsa Activar":!String.IsNullOrEmpty(c.ServerError)?c.ServerError:(!String.IsNullOrEmpty(c.ServerResult)&&c.ServerResult=="LOGIN_RECHAZADO")?"Login NVR rechazado":c.Count>0?"Sesion terminada": "Sin imagen (ver JSON)";
            c.Ended=true;
        }
    }
    void ReadServerResult(Channel c){
        // The server publishes the final state shortly after closing the HTTP stream.
        for(int i=0;i<5&&!stopping;i++){
            try{
                var req=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:18764/channels");
                req.Proxy=null;req.AllowAutoRedirect=false;req.Timeout=5000;req.ReadWriteTimeout=5000;
                req.Headers[HttpRequestHeader.Authorization]="Bearer "+controlKey;
                using(var response=req.GetResponse())using(var reader=new StreamReader(response.GetResponseStream())){
                    var data=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
                    var states=(Dictionary<string,object>)data["channels"];
                    var state=(Dictionary<string,object>)states[c.Name];
                    if(Convert.ToString(state["state"])=="finished"){
                        if(state.ContainsKey("result"))c.ServerResult=SafeCode(state["result"]);
                        if(state.ContainsKey("error"))c.ServerError=SafeCode(state["error"]);
                        c.ServerValidated=state.ContainsKey("validated")&&state["validated"] is bool&&(bool)state["validated"];
                        c.ServerCompleted=c.ServerValidated||(state.ContainsKey("completed")&&state["completed"] is bool&&(bool)state["completed"]);
                        return;
                    }
                }
            }catch{}
            Thread.Sleep(150);
        }
    }
    static string SafeCode(object value){
        string text=Convert.ToString(value);
        return Regex.IsMatch(text??"","^[A-Za-z0-9_]{1,100}$")?text:"";
    }
    static double Elapsed(long start,long end){return start>0&&end>=start?Math.Round((end-start)/(double)Stopwatch.Frequency,2):0;}
    void Present(Channel c){
        Image previous=c.Picture.Image;
        if(c.Rotation==0)c.Picture.Image=c.Image;
        else{
            Bitmap rotated=(Bitmap)c.Image.Clone();
            rotated.RotateFlip(c.Rotation==90?RotateFlipType.Rotate90FlipNone:c.Rotation==180?RotateFlipType.Rotate180FlipNone:RotateFlipType.Rotate270FlipNone);
            c.Picture.Image=rotated;
        }
        if(previous!=null&&previous!=c.Image)previous.Dispose();
        c.Picture.Invalidate();
    }
    void Blank(Channel c){
        if(c.Blanked && c.Picture.Image==null)return;
        Image previous=c.Picture.Image;
        c.Picture.Image=null;
        if(previous!=null&&previous!=c.Image)previous.Dispose();
        c.Blanked=true;c.Picture.Invalidate();
    }
    static bool Retryable(Channel c){
        // Never retry authentication errors, unknown results or a user stop.
        if(c.Name=="CLOUDEDGE"||c.RequestedStop||c.ServerResult=="LOGIN_RECHAZADO"||c.AuthRejected)return false;
        switch(c.ServerError){
            case "TIMESTAMP_EXTENDIDO_INCONSISTENTE":
            case "TimeoutError":
            case "ConnectionResetError":
            case "ConnectionAbortedError":
            case "BrokenPipeError": return true;
            default:return false;
        }
    }
    void HandleEnd(Channel c,long now){
        if(c.EndHandled||!c.Ended||(c.Worker!=null&&c.Worker.IsAlive))return;
        c.EndHandled=true;c.TotalFrames+=c.Count;
        if(c.History.Count>=32)c.History.RemoveAt(0);
        c.History.Add(new Dictionary<string,object>{{"Sesion",c.Sessions},{"Calidad",c.ActiveQuality},{"AnchoVisor",c.Width},{"AltoVisor",c.Height},{"Fotogramas",c.Count},{"Segundos",Elapsed(c.StartedTicks,c.FinishedTicks)},{"ResultadoServidor",c.ServerResult},{"ErrorServidor",c.ServerError},{"ValidadaServidor",c.ServerValidated},{"CompletaServidor",c.ServerCompleted},{"CodigoSalidaFFmpeg",c.ExitCode}});
        if(!String.IsNullOrEmpty(c.ServerError))c.LastFailure=c.ServerError;
        Blank(c);
        if(stopping||!c.Desired||c.RequestedStop||c.Name=="CLOUDEDGE"){
            c.Desired=false;c.RetryAt=0;return;
        }
        // Renew bounded sessions only after confirmed completion.
        if(c.ServerCompleted&&c.Count>0&&c.ExitCode==0&&String.IsNullOrEmpty(c.ServerError)){
            c.FailureStreak=0;c.Renewals++;c.RetryAt=now+Stopwatch.Frequency;
            c.Message=c.ServerValidated?"Renovando sesion":"Renovando (calidad parcial)";return;
        }
        if(Retryable(c)&&c.FailureStreak<3){
            int delay=5*(1<<c.FailureStreak);
            c.FailureStreak++;c.Retries++;c.RetryAt=now+(long)delay*Stopwatch.Frequency;
            c.Message="Reconectando "+c.FailureStreak+"/3: "+c.ServerError;return;
        }
        if(Retryable(c))c.Message="Limite de reconexion (3): "+c.ServerError;
        c.Desired=false;c.RetryAt=0;
    }
    void RefreshFrames() {
        long now=Stopwatch.GetTimestamp();
        Channel due=null;
        foreach(Channel c in channels){
            HandleEnd(c,now);
            lock(c.Gate){
                bool live=!c.Ended&&!c.RequestedStop&&c.Count>0&&now-c.LastFrameTicks<=3L*Stopwatch.Frequency;
                if(live&&(c.Count!=c.Drawn||c.Blanked)){
                    BitmapData d=c.Image.LockBits(new Rectangle(0,0,c.Width,c.Height),ImageLockMode.WriteOnly,PixelFormat.Format24bppRgb);
                    try {for(int y=0;y<c.Height;y++)Marshal.Copy(c.Latest,y*c.Width*3,IntPtr.Add(d.Scan0,y*d.Stride),c.Width*3);} finally {c.Image.UnlockBits(d);}
                    c.Drawn=c.Count;Present(c);c.Blanked=false;
                }else if(!live&&!c.Blanked)Blank(c);
                string status=c.Ended?c.Message:c.RequestedStop?"Cerrando visor":c.Count>0?(live?"Recibiendo video":"Sin fotogramas >3s"):(c.Name=="CLOUDEDGE"?"Despertando / preparando "+(int)Elapsed(c.StartedTicks,now)+" s (hasta 145 s)":"Conectando");
                if(c.Ended&&c.Desired&&c.RetryAt>0)status+=" ("+Math.Max(0,(int)Math.Ceiling((c.RetryAt-now)/(double)Stopwatch.Frequency))+" s)";
                c.Status.Text=c.Name+" "+c.Quality+" | "+status+" | "+c.Count+" f | "+c.Rotation+"°";
                c.Status.ForeColor=live?Color.LightGreen:c.Ended&&!c.Desired?Color.White:Color.Gold;
                c.Toggle.Text=c.Desired||!c.Ended?"Detener visor":c.Name=="CLOUDEDGE"?("Activar ("+cloudSeconds+" s)"):"Activar directo";
                c.Toggle.Enabled=!c.RequestedStop||c.Ended;
                if(c.QualityButton!=null)c.QualityButton.Enabled=hdAvailable&&c.Ended&&!c.Desired&&(c.Worker==null||!c.Worker.IsAlive);
            }
            if(due==null&&c.Desired&&c.Ended&&c.EndHandled&&c.RetryAt>0&&now>=c.RetryAt&&(c.Worker==null||!c.Worker.IsAlive))due=c;
        }
        // One request per timer tick; no duplicate or concurrent request for the same channel.
        if(due!=null&&!stopping){due.RetryAt=0;Activate(due);}
    }
    void StopAll(){
        if(stopping)return;stopping=true;timer.Stop();
        foreach(Channel c in channels){c.Desired=false;c.RetryAt=0;if(!c.Ended)c.RequestedStop=true;}
        foreach(Channel c in channels)try{if(c.P!=null&&!c.P.HasExited)c.P.Kill();}catch{}
        foreach(Channel c in channels){if(c.Worker!=null)c.Worker.Join(1500);try{if(c.P!=null&&c.P.HasExited)c.ExitCode=c.P.ExitCode;}catch{}}
        foreach(Channel c in channels){
            if(c.Ended&&(c.Worker==null||!c.Worker.IsAlive))HandleEnd(c,Stopwatch.GetTimestamp());
            try{if(c.P!=null)c.P.Dispose();}catch{}
        }
    }
    static string Q(string value){
        if(value==null)return "null";
        var b=new StringBuilder("\"");
        foreach(char ch in value){if(ch=='"'||ch=='\\'){b.Append('\\');b.Append(ch);}else if(ch<32){b.Append("\\u");b.Append(((int)ch).ToString("x4"));}else b.Append(ch);}
        return b.Append('"').ToString();
    }
    static string B(bool v){return v?"true":"false";}
    public string Report(){
        var rows=new List<Dictionary<string,object>>();
        foreach(Channel c in channels){
            string[] logs;lock(c.ErrorText)logs=c.ErrorText.ToArray();
            rows.Add(new Dictionary<string,object>{{"Canal",c.Name},{"CalidadUltimaSesion",c.ActiveQuality},{"AnchoVisor",c.Width},{"AltoVisor",c.Height},{"SesionesSolicitadas",c.Sessions},{"FotogramasUltimaSesion",c.Count},{"RotacionGrados",c.Rotation},{"CodigoSalidaFFmpeg",c.ExitCode},{"DetenidoPorUsuario",c.RequestedStop},{"SegundosUltimaSesion",Elapsed(c.StartedTicks,c.FinishedTicks>0?c.FinishedTicks:Stopwatch.GetTimestamp())},{"SegundosPrimerFotograma",c.FirstFrameTicks>0?(object)Elapsed(c.StartedTicks,c.FirstFrameTicks):null},{"ResultadoServidor",c.ServerResult},{"ErrorServidor",c.ServerError},{"ErroresFFmpeg",logs},{"FotogramasAcumulados",c.TotalFrames+(c.EndHandled?0:c.Count)},{"RenovacionesProgramadas",c.Renewals},{"ReintentosProgramados",c.Retries},{"UltimoFallo",c.LastFailure},{"HistorialSesiones",c.History}});
        }
        return json.Serialize(new Dictionary<string,object>{{"Diagnostico","VICECAM-WINDOWS-30H"},{"Resultado","CLIENTE_FINALIZADO"},{"Canales",rows},{"CambiosVista",focusChanges},{"PreferenciasCargadas",prefsLoaded},{"PreferenciasGuardadas",prefsSaves}});
    }
}

internal static class ViceCamNative {
    static readonly string Root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ViceCam-Public-Review");
    static readonly string SshDir=Path.Combine(Root,"ssh-restricted");
    static readonly string Identity=Path.Combine(SshDir,"id_ed25519");
    static readonly string Config=Path.Combine(SshDir,"ssh_config");
    static readonly string Marker=Path.Combine(SshDir,"verified.txt");
    static readonly string Cred=Path.Combine(Root,"camera-credentials.dpapi.json");
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer();
    static readonly string[] Names={"NVR1","NVR2","NVR3","NVR4","TAPO"};
    static readonly int[] Ports={18764,18765,18766,18767,18768,18769};
    static void Require(bool good,string code){if(!good)throw new InvalidOperationException(code);}
    static void CheckPath(string p){
        if(File.Exists(p)||Directory.Exists(p))Require((File.GetAttributes(p)&FileAttributes.ReparsePoint)==0,"RUTA_REPARSE_POINT");
    }
    static string ReadSmall(string p,int limit){CheckPath(p);Require(File.Exists(p)&&new FileInfo(p).Length<=limit,"ARCHIVO_NO_VALIDO");return File.ReadAllText(p);}
    static void CheckAcl(string p,bool directory){
        CheckPath(p);var sid=WindowsIdentity.GetCurrent().User;
        var sections=AccessControlSections.Access|AccessControlSections.Owner;
        FileSystemSecurity acl=directory?(FileSystemSecurity)Directory.GetAccessControl(p,sections):File.GetAccessControl(p,sections);
        Require(acl.GetOwner(typeof(SecurityIdentifier)).Value==sid.Value,"PROPIETARIO_SSH_NO_COINCIDE");
        var raw=new RawSecurityDescriptor(acl.GetSecurityDescriptorBinaryForm(),0);
        Require(raw.DiscretionaryAcl!=null,"ACL_SSH_NO_SEGURA");
        bool read=false;
        foreach(FileSystemAccessRule rule in acl.GetAccessRules(true,true,typeof(SecurityIdentifier))){
            if(rule.AccessControlType!=AccessControlType.Allow)continue;
            string who=rule.IdentityReference.Value;
            Require(who==sid.Value||who=="S-1-5-18"||who=="S-1-5-32-544","ACL_SSH_NO_SEGURA");
            if(who==sid.Value&&(rule.FileSystemRights&FileSystemRights.ReadData)!=0&&(rule.PropagationFlags&PropagationFlags.InheritOnly)==0)read=true;
        }
        Require(read,"ACL_SSH_NO_SEGURA");
    }
    static string SshUser, SshHost, TapoUser;
    internal static string MobileOrigin;
    static void LoadSite(){
        var cfg=Json.Deserialize<Dictionary<string,object>>(ReadSmall(Path.Combine(Root,"site.json"),8192));
        Require(cfg!=null&&cfg.Count==4&&cfg.ContainsKey("ssh_user")&&cfg.ContainsKey("ssh_host")&&cfg.ContainsKey("https_host")&&cfg.ContainsKey("tapo_user"),"CONFIG_SITE_INVALIDA");
        SshUser=Val(cfg,"ssh_user");SshHost=Val(cfg,"ssh_host");TapoUser=Val(cfg,"tapo_user");string host=Val(cfg,"https_host");
        Require(Regex.IsMatch(SshUser,@"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\z"),"USUARIO_SSH_INVALIDO");
        Require(SshHost.Length<=253&&Regex.IsMatch(SshHost,@"\A[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?\z"),"HOST_SSH_INVALIDO");
        Require(host.Length<=253&&Regex.IsMatch(host,@"\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net\z"),"HOST_HTTPS_INVALIDO");
        Require(Regex.IsMatch(TapoUser,@"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\z"),"USUARIO_TAPO_INVALIDO");
        MobileOrigin="https://"+host;
    }
    static string Arguments(){
        CheckPath(Root);CheckPath(SshDir);CheckPath(Identity);CheckPath(Config);CheckPath(Marker);CheckPath(Path.Combine(SshDir,"known_hosts"));
        Require(Directory.Exists(SshDir)&&File.Exists(Identity)&&File.Exists(Config)&&File.Exists(Marker),"IDENTIDAD_SSH_NO_DISPONIBLE");
        CheckAcl(SshDir,true);CheckAcl(Identity,false);CheckAcl(Config,false);CheckAcl(Path.Combine(SshDir,"known_hosts"),false);
        Require(ReadSmall(Config,4096)=="# ViceCam 30F\n","CONFIG_SSH_NO_VERIFICADA");
        string pub=ReadSmall(Identity+".pub",4096).Trim();
        var match=Regex.Match(pub,"^ssh-ed25519 ([A-Za-z0-9+/=]+)(?: [^\\r\\n]*)?$");
        Require(match.Success&&ReadSmall(Marker,4096).Trim()==match.Groups[1].Value,"IDENTIDAD_NO_VERIFICADA");
        return "-T -F \""+Config+"\" -i \""+Identity+"\" -o IdentitiesOnly=yes -o IdentityAgent=none -o BatchMode=yes -o PreferredAuthentications=publickey -o StrictHostKeyChecking=yes -o UserKnownHostsFile=\""+Path.Combine(SshDir,"known_hosts")+"\" -o GlobalKnownHostsFile=none -o ClearAllForwardings=yes -o ConnectTimeout=10 -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o LogLevel=ERROR "+SshUser+"@"+SshHost;
    }
    static string FindFfmpeg(){
        foreach(string raw in (Environment.GetEnvironmentVariable("PATH")??"").Split(';')){
            try{string dir=Environment.ExpandEnvironmentVariables(raw.Trim().Trim('"'));if(!Path.IsPathRooted(dir))continue;string f=Path.Combine(dir,"ffmpeg.exe");if(File.Exists(f))return Path.GetFullPath(f);}catch{}
        }
        throw new InvalidOperationException("FFMPEG_NO_LOCALIZADO");
    }
    static string ReadControl(string ssh,string args){
        var psi=new ProcessStartInfo(ssh,args+" vicecam-key-v1"){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true};
        using(var p=Process.Start(psi)){
            try{
                var output=p.StandardOutput.ReadToEndAsync();var err=p.StandardError.ReadToEndAsync();p.StandardInput.Close();
                Require(p.WaitForExit(20000),"SSH_PRUEBA_TIEMPO_AGOTADO");
                Require(output.Wait(2000)&&err.Wait(2000),"SSH_PRUEBA_SIN_CIERRE");
                string key=output.Result.Trim();Require(p.ExitCode==0&&Regex.IsMatch(key,"^[a-f0-9]{64}$"),"CLAVE_CONTROL_RESTRINGIDA_NO_RECUPERADA");return key;
            }finally{try{if(!p.HasExited){p.Kill();p.WaitForExit(2000);}}catch{}}
        }
    }
    static Dictionary<string,object> Api(int port,string path,string key){
        var req=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:"+port+path);
        req.Proxy=null;req.AllowAutoRedirect=false;req.KeepAlive=false;req.Timeout=15000;req.ReadWriteTimeout=15000;
        if(!String.IsNullOrEmpty(key))req.Headers[HttpRequestHeader.Authorization]="Bearer "+key;
        using(var res=req.GetResponse())using(var reader=new StreamReader(res.GetResponseStream()))return Json.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
    }
    static string Val(Dictionary<string,object> d,string name){object v;return d.TryGetValue(name,out v)?Convert.ToString(v,CultureInfo.InvariantCulture):"";}
    static string Decode(string text,int version){
        if(String.IsNullOrEmpty(text))return "";
        byte[] cipher;
        if(version==2)cipher=Convert.FromBase64String(text);
        else{Require(Regex.IsMatch(text,"^(?:[0-9a-fA-F]{2})+$"),"DPAPI_FORMATO_INVALIDO");cipher=new byte[text.Length/2];for(int i=0;i<cipher.Length;i++)cipher[i]=Convert.ToByte(text.Substring(i*2,2),16);}
        byte[] plain=null;
        try{plain=ProtectedData.Unprotect(cipher,null,DataProtectionScope.CurrentUser);Require(plain.Length%2==0,"DPAPI_FORMATO_INVALIDO");return Encoding.Unicode.GetString(plain);}
        finally{if(plain!=null)Array.Clear(plain,0,plain.Length);Array.Clear(cipher,0,cipher.Length);}
    }
    static string Hash(string path){using(var sha=SHA256.Create())using(var f=File.OpenRead(path))return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant();}
    static void WriteReport(string name,Dictionary<string,object> data){
        CheckPath(Root);string p=Path.Combine(Root,name);CheckPath(p);string tmp=p+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{File.WriteAllText(tmp,Json.Serialize(data),new UTF8Encoding(false));if(File.Exists(p))File.Replace(tmp,p,null);else File.Move(tmp,p);}
        finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
    [STAThread]
    static int Main(string[] args){
        bool verify=args.Length==1&&args[0]=="--verify";
        string reportName=verify?"native_verificacion_35A.json":"ultimo_resultado_35A.json";
        string phase="INICIO";string key=null,nvr=null,tapo=null;int exit=1;
        var report=new Dictionary<string,object>{{"Diagnostico",verify?"VICECAM-NATIVO-30H-VERIFICACION":"VICECAM-WINDOWS-30H"},{"Resultado","ERROR"},{"ServidorModificado",false},{"CamarasContactadas",false},{"EjecutableNativo",true}};
        ViceCamRestrictedRelay relay=null;
        try{
            Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
            if(args.Length==1&&args[0]=="--verify-history-ui"){try{return ViceCamHistoryForm.SelfTest()?0:1;}catch{return 2;}}
            if(args.Length>0&&!verify){
                throw new InvalidOperationException("ARGUMENTOS_NO_ADMITIDOS");
            }
            phase="CONFIGURACION_SITE";LoadSite();phase="VALIDAR_IDENTIDAD";string ssh=Path.Combine(Environment.SystemDirectory,"OpenSSH","ssh.exe");Require(File.Exists(ssh),"OPENSSH_NO_LOCALIZADO");string sshArgs=Arguments();
            phase="VALIDAR_FFMPEG";string ffmpeg=FindFfmpeg();
            phase="CARGAR_DPAPI";var data=Json.Deserialize<Dictionary<string,object>>(ReadSmall(Cred,32768));int version=Convert.ToInt32(data["version"]);Require(version==1||version==2,"VERSION_CREDENCIALES_NO_ADMITIDA");
            nvr=Decode(Val(data,"nvr"),version);tapo=Decode(Val(data,"tapo"),version);Require(!String.IsNullOrEmpty(nvr)&&!String.IsNullOrEmpty(tapo),"CREDENCIALES_INCOMPLETAS");
            phase="CLAVE_CONTROL";key=ReadControl(ssh,sshArgs);
            phase="PUENTE_LOCAL";relay=new ViceCamRestrictedRelay(ssh,sshArgs,Ports);
            phase="API_HEALTH";var health=Api(18764,"/health",null);Require(Val(health,"service")=="ViceCam"&&Val(health,"version")=="0.1.0","API_NO_CORRESPONDE_A_VICECAM");
            bool hd=Val(health,"revision")=="30H-r3"&&Val(health,"max_hd_seconds")=="120";
            int maxHd=1, parsedHd; if(Int32.TryParse(Val(health,"max_hd_sessions"),out parsedHd))maxHd=Math.Max(1,Math.Min(2,parsedHd));
            int seconds=(hd||Val(health,"revision")=="30C-r2")&&Val(health,"max_nvr_seconds")=="600"?600:120;
            phase="API_CHANNELS";var inv=Api(18764,"/channels",key);var channels=(Dictionary<string,object>)inv["channels"];foreach(string name in Names)Require(channels.ContainsKey(name),"INVENTARIO_INCOMPLETO");
            bool cloud=false;int cloudDuration=30;
            if(verify){report["Resultado"]="EJECUTABLE_VERIFICADO";report["CamarasContactadas"]=false;}
            else{
                phase="VISOR";using(var form=new ViceCam30D(ffmpeg,key,nvr,TapoUser,tapo,seconds,hd,maxHd,cloudDuration)){Application.Run(form);report=Json.Deserialize<Dictionary<string,object>>(form.Report());}
                report["LimpiezaWindows"]=new Dictionary<string,object>{{"Eliminados",new string[0]},{"BytesLiberados",0}};report["ServidorModificado"]=false;
            }
            report["EjecutableNativo"]=true;report["SSHRestringido"]=true;report["CredencialesDPAPICargadas"]=true;report["ServidorVersion"]=Val(health,"version");report["ServidorRevision"]=Val(health,"revision");report["DuracionNVR"]=seconds;report["SelectorHDDisponible"]=hd;report["MaxHD"]=maxHd;report["AdaptadorCloudEdgeDisponible"]=cloud;report["DuracionCloudEdge"]=cloudDuration;report["Puente"]=relay.Statistics();exit=0;
        }catch(Exception e){
            report["Resultado"]="ERROR";report["Fase"]=phase;report["Error"]=e is InvalidOperationException&&Regex.IsMatch(e.Message,"^[A-Z0-9_]{3,100}$")?e.Message:e.GetType().Name;
            if(!verify)MessageBox.Show("No se pudo iniciar ViceCam: "+report["Error"]+". Consulta ultimo_resultado.json.","ViceCam",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        }finally{if(relay!=null)relay.Dispose();key=null;nvr=null;tapo=null;}
        try{WriteReport(reportName,report);}catch{exit=1;}
        return exit;
    }
}

public sealed class ViceCamHistoryForm : Form {
    static string Origin { get { return ViceCamNative.MobileOrigin; } }
    const int W=640,H=480,FrameBytes=W*H*3;
    readonly string ffmpeg,nvr;
    readonly CookieContainer cookies=new CookieContainer();
    readonly DateTimePicker date=new DateTimePicker(), begin=new DateTimePicker(), end=new DateTimePicker();
    readonly ComboBox camera=new ComboBox();
    readonly TextBox password=new TextBox();
    readonly ListView rows=new ListView();
    readonly NumericUpDown offset=new NumericUpDown();
    readonly Button search=new Button(), prev=new Button(), next=new Button(), play=new Button(), stop=new Button(), download=new Button();
    readonly Label state=new Label();
    readonly PictureBox picture=new PictureBox();
    readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer();
    readonly object frameLock=new object();
    readonly Bitmap bitmap=new Bitmap(W,H,PixelFormat.Format24bppRgb);
    byte[] latest=new byte[FrameBytes]; long frames,drawn;
    bool logged,busy,closing,allowClose,finalizing; CancellationTokenSource operation;
    int page; long total; Dictionary<string,object> filters;
    sealed class Row {public string Id;public int Seconds;public string Camera;}
    public ViceCamHistoryForm(string ff,string key){
        ffmpeg=ff;nvr=key;Text="ViceCam Windows 0.2.5 | Historial NVR";Size=new Size(1150,760);MinimumSize=new Size(850,600);StartPosition=FormStartPosition.CenterParent;
        BackColor=Color.FromArgb(22,27,34);ForeColor=Color.White;
        var root=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=1,RowCount=5,Padding=new Padding(8)};
        root.RowStyles.Add(new RowStyle(SizeType.Absolute,42));root.RowStyles.Add(new RowStyle(SizeType.Absolute,43));root.RowStyles.Add(new RowStyle(SizeType.Percent,42));root.RowStyles.Add(new RowStyle(SizeType.Absolute,39));root.RowStyles.Add(new RowStyle(SizeType.Percent,58));Controls.Add(root);
        var login=Bar();login.Controls.Add(Lab("Clave ViceCam Mobile"));password.UseSystemPasswordChar=true;password.MaxLength=128;password.Width=200;login.Controls.Add(password);login.Controls.Add(Lab("Acceso HTTPS privado · Tailscale"));root.Controls.Add(login,0,0);
        var bar=Bar();camera.DropDownStyle=ComboBoxStyle.DropDownList;camera.Items.AddRange(new object[]{"Todas","NVR1","NVR2","NVR3","NVR4"});camera.SelectedIndex=0;camera.Width=116;
        date.Format=DateTimePickerFormat.Short;date.Width=110;date.MinDate=new DateTime(2000,1,1);date.MaxDate=new DateTime(2099,12,31);date.Value=DateTime.Today;
        foreach(var t in new[]{begin,end}){t.Format=DateTimePickerFormat.Custom;t.CustomFormat="HH:mm:ss";t.ShowUpDown=true;t.Width=90;}
        begin.Value=DateTime.Today;end.Value=DateTime.Today.AddDays(1).AddSeconds(-1);
        bar.Controls.AddRange(new Control[]{Lab("Cámara"),camera,Lab("Fecha"),date,Lab("Desde"),begin,Lab("Hasta"),end});Configure(search,"Buscar");bar.Controls.Add(search);root.Controls.Add(bar,0,1);
        rows.Dock=DockStyle.Fill;rows.View=View.Details;rows.FullRowSelect=true;rows.MultiSelect=false;rows.HideSelection=false;rows.BackColor=Color.FromArgb(35,42,52);rows.ForeColor=Color.White;
        foreach(string s in new[]{"Cámara","Tipo","Inicio","Fin","Duración (s)"})rows.Columns.Add(s,140);root.Controls.Add(rows,0,2);
        var actions=Bar();Configure(prev,"Anterior");Configure(next,"Siguiente");Configure(play,"Reproducir tramo");Configure(stop,"Detener");Configure(download,"Guardar grabación…");offset.Width=75;offset.Minimum=0;offset.Increment=60;offset.Maximum=0;state.AutoSize=true;state.Padding=new Padding(4,8,0,0);state.Text="Selecciona los filtros y pulsa Buscar.";actions.Controls.AddRange(new Control[]{prev,next,Lab("Inicio + segundos"),offset,play,download,stop,state});root.Controls.Add(actions,0,3);
        picture.Dock=DockStyle.Fill;picture.SizeMode=PictureBoxSizeMode.Zoom;picture.BackColor=Color.Black;root.Controls.Add(picture,0,4);
        search.Click+=async delegate{await Search(true,0);};prev.Click+=async delegate{await Search(false,page-1);};next.Click+=async delegate{await Search(false,page+1);};play.Click+=async delegate{await Play();};download.Click+=async delegate{await Download();};stop.Click+=delegate{if(operation!=null)operation.Cancel();};rows.SelectedIndexChanged+=delegate{var r=Selected();offset.Maximum=r==null?0:r.Seconds-1;offset.Value=0;RefreshButtons();};
        timer.Interval=100;timer.Tick+=delegate{DrawFrame();};timer.Start();RefreshButtons();
        FormClosing+=delegate(object sender,FormClosingEventArgs e){if(allowClose)return;e.Cancel=true;closing=true;if(operation!=null)operation.Cancel();if(!busy&&!finalizing)BeginInvoke((Action)(async delegate{await FinishClose();}));};
        FormClosed+=delegate{timer.Stop();timer.Dispose();picture.Image=null;bitmap.Dispose();password.Clear();};
    }
    static FlowLayoutPanel Bar(){return new FlowLayoutPanel{Dock=DockStyle.Fill,WrapContents=false,AutoScroll=true};}
    static Label Lab(string s){return new Label{Text=s,AutoSize=true,Padding=new Padding(3,8,0,0)};}
    static void Configure(Button b,string s){b.Text=s;b.AutoSize=true;b.FlatStyle=FlatStyle.Flat;b.ForeColor=Color.White;}
    Row Selected(){return rows.SelectedItems.Count==1?(Row)rows.SelectedItems[0].Tag:null;}
    void RefreshButtons(){bool ok=!busy&&!closing;search.Enabled=ok;prev.Enabled=ok&&filters!=null&&page>0;next.Enabled=ok&&filters!=null&&(page+1L)*10<total&&page<10000;play.Enabled=ok&&Selected()!=null;download.Enabled=ok&&logged&&Selected()!=null;stop.Enabled=busy&&!closing;password.Enabled=ok&&!logged;date.Enabled=begin.Enabled=end.Enabled=camera.Enabled=rows.Enabled=offset.Enabled=ok;}
    static string Value(Dictionary<string,object> d,string k){object o;return d.TryGetValue(k,out o)?Convert.ToString(o,CultureInfo.InvariantCulture):"";}
    static string Id(string x){if(!Regex.IsMatch(x??"", "^[a-f0-9]{32}$"))throw new InvalidOperationException("ID_NO_VALIDO");return x;}
    byte[] Request(string path,object body,int cap,CancellationToken ct){
        if(!Regex.IsMatch(path,@"^/(?:health|login|logout|history/search|history/start|stop|status\?id=[a-f0-9]{32}|media/[a-f0-9]{32}/(?:live\.m3u8|seg[0-9]{6}\.ts))$"))throw new InvalidOperationException("RUTA_NO_VALIDADA");
        ct.ThrowIfCancellationRequested();ServicePointManager.SecurityProtocol|=(SecurityProtocolType)3072;var q=(HttpWebRequest)WebRequest.Create(Origin+path);q.Proxy=null;q.AllowAutoRedirect=false;q.KeepAlive=false;q.Timeout=8000;q.ReadWriteTimeout=8000;q.CookieContainer=cookies;
        using(ct.Register(delegate{try{q.Abort();}catch{}})){
            if(body!=null){q.Method="POST";q.ContentType="application/json";q.Headers["Origin"]=Origin;q.Headers["X-ViceCam"]="1";byte[] b=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(body));try{if(b.Length>4096)throw new InvalidOperationException("SOLICITUD_LIMITE");q.ContentLength=b.Length;using(var s=q.GetRequestStream())s.Write(b,0,b.Length);}finally{Array.Clear(b,0,b.Length);}}
            try{using(var r=(HttpWebResponse)q.GetResponse())using(var s=r.GetResponseStream())using(var m=new MemoryStream()){
                if(r.ContentLength>cap)throw new InvalidOperationException("RESPUESTA_LIMITE");byte[] b=new byte[32768];int n;while((n=s.Read(b,0,b.Length))>0){ct.ThrowIfCancellationRequested();if(m.Length+n>cap)throw new InvalidOperationException("RESPUESTA_LIMITE");m.Write(b,0,n);}return m.ToArray();
            }}catch(WebException e){ct.ThrowIfCancellationRequested();var res=e.Response as HttpWebResponse;if(res!=null){int code=(int)res.StatusCode;res.Close();throw new InvalidOperationException("HTTP_"+code);}throw new InvalidOperationException("HTTPS_NO_DISPONIBLE_COMPRUEBA_TAILSCALE");}
        }
    }
    Dictionary<string,object> Api(string p,object b,CancellationToken ct){return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(Encoding.UTF8.GetString(Request(p,b,262144,ct)));}
    static string ErrorCode(Exception ex){return ex is InvalidOperationException&&Regex.IsMatch(ex.Message,"^[A-Z0-9_]{1,100}$")?ex.Message:ex is OperationCanceledException?"CANCELADO":ex.GetType().Name;}
    async Task Run(Func<CancellationToken,Task> fn){if(busy||closing)return;busy=true;operation=new CancellationTokenSource();RefreshButtons();try{await fn(operation.Token);}catch(Exception e){state.Text="Historial: "+ErrorCode(e);if(ErrorCode(e)=="HTTP_401"){logged=false;filters=null;rows.Items.Clear();}}finally{operation.Dispose();operation=null;busy=false;RefreshButtons();}if(closing)await FinishClose();}
    async Task Search(bool fresh,int target){
        if(target<0||target>10000||!fresh&&filters==null)return;
        string pw=password.Text;password.Clear();if(!logged&&String.IsNullOrEmpty(pw)){state.Text="Introduce la clave de ViceCam Mobile.";return;}
        var query=fresh?new Dictionary<string,object>{{"date",date.Value.ToString("yyyy-MM-dd",CultureInfo.InvariantCulture)},{"begin",begin.Value.ToString("HH:mm:ss",CultureInfo.InvariantCulture)},{"end",end.Value.ToString("HH:mm:ss",CultureInfo.InvariantCulture)},{"channels",new[]{15,1,2,4,8}[camera.SelectedIndex]}}:new Dictionary<string,object>(filters);
        if(fresh&&begin.Value.TimeOfDay>=end.Value.TimeOfDay){state.Text="La hora final debe ser posterior a la inicial.";return;}
        await Run(async ct=>{
            state.Text="Consultando catálogo…";rows.Items.Clear();filters=null;
            if(!logged){await Task.Run(()=>Api("/login",new {password=pw},ct),ct);logged=true;}pw=null;
            var body=new Dictionary<string,object>(query);body["page"]=target;body["password"]=nvr;
            var reply=await Task.Run(()=>Api("/history/search",body,ct),ct);ct.ThrowIfCancellationRequested();body.Clear();
            long count=Convert.ToInt64(reply["total"],CultureInfo.InvariantCulture);var entries=reply["rows"] as System.Collections.IEnumerable;if(count<0||entries==null)throw new InvalidOperationException("CATALOGO_NO_VALIDO");
            var list=new List<ListViewItem>();foreach(object obj in entries){var d=obj as Dictionary<string,object>;if(d==null||list.Count>=10)throw new InvalidOperationException("CATALOGO_NO_VALIDO");int sec=Convert.ToInt32(d["seconds"]);string ch=Value(d,"channel");if(sec<1||sec>86400||Array.IndexOf(new[]{"NVR1","NVR2","NVR3","NVR4"},ch)<0)throw new InvalidOperationException("REGISTRO_NO_VALIDO");var row=new Row{Id=Id(Value(d,"id")),Seconds=sec,Camera=ch};list.Add(new ListViewItem(new[]{ch,Value(d,"type"),Value(d,"begin"),Value(d,"end"),sec.ToString()}){Tag=row});}
            rows.Items.AddRange(list.ToArray());filters=query;page=target;total=count;state.Text=count+" registros · página "+(page+1)+" / "+Math.Max(1,(count+9)/10);if(rows.Items.Count>0)rows.Items[0].Selected=true;
        });
    }
    void DrawFrame(){lock(frameLock){if(drawn==frames)return;var data=bitmap.LockBits(new Rectangle(0,0,W,H),ImageLockMode.WriteOnly,PixelFormat.Format24bppRgb);try{Marshal.Copy(latest,0,data.Scan0,FrameBytes);}finally{bitmap.UnlockBits(data);}drawn=frames;}picture.Image=bitmap;picture.Invalidate();}
    async Task Play(){var row=Selected();if(row==null||!logged)return;int off=(int)offset.Value;await Run(async ct=>{picture.Image=null;lock(frameLock){frames=drawn=0;}state.Text="Preparando tramo histórico…";var progress=new Progress<string>(s=>{if(!closing)state.Text=s;});await Task.Run(()=>PlayWorker(row.Id,off,ct,progress),ct);});}
    void PlayWorker(string row,int off,CancellationToken ct,IProgress<string> progress){
        string sid=null;Process proc=null;Task reader=null,heartbeat=null;CancellationTokenSource heartbeatStop=null;int exit=-1;string finalState="";long received=0;
        using(var timeout=CancellationTokenSource.CreateLinkedTokenSource(ct)){
            timeout.CancelAfter(150000);var token=timeout.Token;
            try{
                var started=Api("/history/start",new {id=Id(row),offset=off},token);sid=Id(Value(started,"id"));
                var psi=new ProcessStartInfo(ffmpeg,"-hide_banner -loglevel error -nostdin -re -probesize 65536 -analyzeduration 1000000 -f mpegts -threads 1 -i pipe:0 -map 0:v:0 -an -sn -dn -vf scale=640:480:force_original_aspect_ratio=decrease,pad=640:480:(ow-iw)/2:(oh-ih)/2 -c:v rawvideo -threads 1 -pix_fmt bgr24 -f rawvideo pipe:1"){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true};psi.EnvironmentVariables.Remove("FFREPORT");
                proc=Process.Start(psi);proc.ErrorDataReceived+=delegate{};proc.BeginErrorReadLine();
                using(token.Register(delegate{try{if(!proc.HasExited)proc.Kill();}catch{}})){
                    var p=proc;reader=Task.Run(()=>{byte[] b=new byte[FrameBytes];var s=p.StandardOutput.BaseStream;while(!token.IsCancellationRequested){int pos=0;while(pos<b.Length){int n=s.Read(b,pos,b.Length-pos);if(n==0)return;pos+=n;}lock(frameLock){byte[] old=latest;latest=b;b=old;frames++;}}});
                    heartbeatStop=CancellationTokenSource.CreateLinkedTokenSource(token);var hct=heartbeatStop.Token;string hid=sid;heartbeat=Task.Run(()=>{while(!hct.WaitHandle.WaitOne(5000)){try{Api("/status?id="+hid,null,hct);}catch{if(hct.IsCancellationRequested)return;}}});
                    var sent=new HashSet<string>();bool finished=false;string path="/media/"+sid+"/";
                    while(!finished){token.ThrowIfCancellationRequested();var status=Api("/status?id="+sid,null,token);finished=Value(status,"state")=="finished";finalState=Value(status,"result");bool ready=Value(status,"ready")=="True";
                        if(ready){string playlist=Encoding.UTF8.GetString(Request(path+"live.m3u8",null,65536,token));foreach(string name in SegmentNames(playlist)){if(sent.Contains(name))continue;if(sent.Count>=64)throw new InvalidOperationException("LIMITE_SEGMENTOS");byte[] data=Request(path+name,null,4*1024*1024,token);received+=data.Length;if(received>32L*1024*1024)throw new InvalidOperationException("LIMITE_BYTES");proc.StandardInput.BaseStream.Write(data,0,data.Length);proc.StandardInput.BaseStream.Flush();sent.Add(name);progress.Report("Reproduciendo tramo · "+sent.Count+" segmentos");}}
                        if(!finished&&token.WaitHandle.WaitOne(900))token.ThrowIfCancellationRequested();
                    }
                    proc.StandardInput.Close();if(!proc.WaitForExit(15000))throw new InvalidOperationException("DECODIFICADOR_TIMEOUT");exit=proc.ExitCode;if(reader!=null&&!reader.Wait(3000))throw new InvalidOperationException("LECTOR_TIMEOUT");token.ThrowIfCancellationRequested();long f;lock(frameLock){f=frames;}if(f==0||exit!=0)throw new InvalidOperationException("HISTORIAL_SIN_FOTOGRAMAS");progress.Report(finalState=="HISTORIAL_FIN"?"Tramo finalizado · "+f+" fotogramas":"Tramo parcial · "+f+" fotogramas");
                }
            }finally{if(heartbeatStop!=null){heartbeatStop.Cancel();try{if(heartbeat!=null)heartbeat.Wait(10000);}catch{}heartbeatStop.Dispose();}if(proc!=null){try{if(!proc.HasExited)proc.Kill();proc.WaitForExit(2000);}catch{}try{if(reader!=null)reader.Wait(2000);}catch{}proc.Dispose();}if(sid!=null)try{Api("/stop",new {id=sid},CancellationToken.None);}catch{progress.Report("Cierre remoto no confirmado · caducará por inactividad");}}
        }
    }
    const int MaxDownload=256*1024*1024, MaxBlock=4*1024*1024;
    static byte[] ReadExact(Stream input,int n,CancellationToken ct){
        var b=new byte[n];int p=0;while(p<n){ct.ThrowIfCancellationRequested();int k=input.Read(b,p,n-p);if(k<=0)throw new InvalidOperationException("DESCARGA_INCOMPLETA");p+=k;}return b;
    }
    static long ReceiveDownload(Stream input,Stream output,CancellationToken ct,IProgress<string> progress){
        var magic=ReadExact(input,7,ct);if(Encoding.ASCII.GetString(magic)!="VCFLV1\n")throw new InvalidOperationException("FORMATO_DESCARGA_INVALIDO");
        long total=0;int blocks=0;var watch=Stopwatch.StartNew();long last=0;
        using(var sha=SHA256.Create()){
            while(true){
                ct.ThrowIfCancellationRequested();if(watch.Elapsed.TotalSeconds>1860)throw new InvalidOperationException("DESCARGA_TIMEOUT");
                var head=ReadExact(input,4,ct);uint n=((uint)head[0]<<24)|((uint)head[1]<<16)|((uint)head[2]<<8)|head[3];
                if(n==0){var expected=ReadExact(input,32,ct);sha.TransformFinalBlock(new byte[0],0,0);if(total<13||!System.Linq.Enumerable.SequenceEqual(expected,sha.Hash))throw new InvalidOperationException("INTEGRIDAD_NO_VALIDADA");if(input.ReadByte()!=-1)throw new InvalidOperationException("DATOS_SOBRANTES");return total;}
                if(n>MaxBlock||total+n>MaxDownload)throw new InvalidOperationException("DESCARGA_LIMITE");
                var data=ReadExact(input,(int)n,ct);
                if(blocks++==0&&(data.Length!=13||data[0]!=70||data[1]!=76||data[2]!=86||data[3]!=1))throw new InvalidOperationException("FLV_NO_VALIDO");
                sha.TransformBlock(data,0,data.Length,data,0);output.Write(data,0,data.Length);total+=data.Length;
                if(progress!=null&&watch.ElapsedMilliseconds-last>=1000){last=watch.ElapsedMilliseconds;progress.Report("Recibidos "+(total/1048576.0).ToString("F1")+" MiB · Detener para cancelar");}
            }
        }
    }
    async Task Download(){
        var row=Selected();if(row==null||!logged||busy||closing)return;
        if(row.Seconds>1800){state.Text="Selecciona un intervalo de hasta 30 minutos.";return;}
        string dest;
        using(var dialog=new SaveFileDialog()){
            dialog.Title="Guardar grabación del NVR";dialog.Filter="Vídeo FLV (*.flv)|*.flv";dialog.DefaultExt="flv";dialog.AddExtension=true;dialog.CheckPathExists=true;dialog.OverwritePrompt=false;dialog.FileName="ViceCam_"+row.Camera+"_"+Convert.ToString(filters["date"],CultureInfo.InvariantCulture).Replace("-","")+"_"+rows.SelectedItems[0].SubItems[2].Text.Replace(":","")+".flv";
            if(dialog.ShowDialog(this)!=DialogResult.OK)return;dest=dialog.FileName;
        }
        if(File.Exists(dest)||Directory.Exists(dest)){state.Text="El archivo ya existe. Elige un nombre nuevo.";return;}
        await Run(async ct=>{state.Text="Solicitando grabación al NVR…";var progress=new Progress<string>(v=>{if(!closing)state.Text=v;});long bytes=await Task.Run(()=>DownloadWorker(row.Id,dest,ct,progress),ct);state.Text="Grabación guardada · "+(bytes/1048576.0).ToString("F1")+" MiB · SHA-256 verificado";});
    }
    long DownloadWorker(string row,string dest,CancellationToken ct,IProgress<string> progress){
        Id(row);string folder=Path.GetDirectoryName(Path.GetFullPath(dest));if(!Directory.Exists(folder)||File.Exists(dest))throw new InvalidOperationException("DESTINO_NO_VALIDO");
        string partial=Path.Combine(folder,".ViceCam-"+Guid.NewGuid().ToString("N")+".part");bool created=false;long count;
        ServicePointManager.SecurityProtocol|=(SecurityProtocolType)3072;
        var q=(HttpWebRequest)WebRequest.Create(Origin+"/history/download");q.Proxy=null;q.AllowAutoRedirect=false;q.KeepAlive=false;q.Timeout=25000;q.ReadWriteTimeout=15000;q.CookieContainer=cookies;q.Method="POST";q.ContentType="application/json";q.Headers["Origin"]=Origin;q.Headers["X-ViceCam"]="1";
        try{
            using(ct.Register(delegate{try{q.Abort();}catch{}})){
                byte[] b=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(new {id=row}));q.ContentLength=b.Length;using(var r=q.GetRequestStream())r.Write(b,0,b.Length);
                using(var r=(HttpWebResponse)q.GetResponse()){
                    if(r.StatusCode!=HttpStatusCode.OK||r.ContentType!="application/octet-stream")throw new InvalidOperationException("RESPUESTA_NO_VALIDADA");
                    using(var input=r.GetResponseStream())using(var output=new FileStream(partial,FileMode.CreateNew,FileAccess.Write,FileShare.None,32768,FileOptions.SequentialScan)){
                        created=true;count=ReceiveDownload(input,output,ct,progress);output.Flush(true);
                    }
                }
                ct.ThrowIfCancellationRequested();File.Move(partial,dest);created=false;return count;
            }
        }catch(WebException e){ct.ThrowIfCancellationRequested();var r=e.Response as HttpWebResponse;if(r!=null){int status=(int)r.StatusCode;r.Close();throw new InvalidOperationException("HTTP_"+status);}throw new InvalidOperationException("DESCARGA_INTERRUMPIDA");}
        finally{if(created)try{File.Delete(partial);}catch{throw new InvalidOperationException("PARCIAL_NO_ELIMINADO");}}
    }
    static bool DownloadSelfTest(){
        var data=new byte[]{70,76,86,1,1,0,0,0,9,0,0,0,0};byte[] hash;using(var h=SHA256.Create())hash=h.ComputeHash(data);
        var framed=new MemoryStream();var magic=Encoding.ASCII.GetBytes("VCFLV1\n");framed.Write(magic,0,magic.Length);framed.Write(new byte[]{0,0,0,13},0,4);framed.Write(data,0,data.Length);framed.Write(new byte[4],0,4);framed.Write(hash,0,hash.Length);byte[] good=framed.ToArray();
        using(var input=new MemoryStream(good))using(var output=new MemoryStream()){if(ReceiveDownload(input,output,CancellationToken.None,null)!=13||!System.Linq.Enumerable.SequenceEqual(data,output.ToArray()))return false;}
        var bad=(byte[])good.Clone();bad[bad.Length-1]^=1;
        foreach(var bytes in new[]{bad, System.Linq.Enumerable.ToArray(System.Linq.Enumerable.Take(good,good.Length-1))}){
            bool rejected=false;try{using(var input=new MemoryStream(bytes))using(var output=new MemoryStream())ReceiveDownload(input,output,CancellationToken.None,null);}catch(InvalidOperationException){rejected=true;}if(!rejected)return false;
        }
        return true;
    }
    static List<string> SegmentNames(string playlist){
        if(!playlist.StartsWith("#EXTM3U",StringComparison.Ordinal))throw new InvalidOperationException("LISTA_HLS_NO_VALIDA");
        var names=new List<string>();var seen=new HashSet<string>();foreach(string raw in playlist.Split('\n')){string name=raw.Trim();if(name.Length==0||name[0]=='#')continue;if(!Regex.IsMatch(name,@"^seg[0-9]{6}\.ts$")||!seen.Add(name)||names.Count>=64)throw new InvalidOperationException("SEGMENTO_NO_VALIDO");names.Add(name);}return names;
    }
    public static bool SelfTest(){
        if(!DownloadSelfTest())return false;
        if(SegmentNames("#EXTM3U\n#EXTINF:2,\nseg000000.ts\n#EXTINF:2,\nseg000001.ts\n#EXT-X-ENDLIST\n").Count!=2)return false;
        foreach(string bad in new[]{"bad","#EXTM3U\n../seg000000.ts","#EXTM3U\nhttps://example.invalid/seg000000.ts","#EXTM3U\nseg000000.ts\nseg000000.ts"}){bool rejected=false;try{SegmentNames(bad);}catch(InvalidOperationException){rejected=true;}if(!rejected)return false;}
        using(var form=new ViceCamHistoryForm("unused","unused")){bool ok=form.camera.Items.Count==5&&form.rows.Columns.Count==5&&form.search.Enabled&&!form.play.Enabled&&!form.download.Enabled&&form.date.Value.Date==DateTime.Today;form.timer.Stop();form.timer.Dispose();form.bitmap.Dispose();return ok;}
    }
    async Task FinishClose(){if(finalizing)return;finalizing=true;RefreshButtons();if(logged){try{await Task.Run(()=>Api("/logout",new Dictionary<string,object>(),CancellationToken.None));}catch{}}logged=false;allowClose=true;Close();}
}
