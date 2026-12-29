using System;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Windows.Forms;
using System.Threading;
using System.Threading.Tasks;
using System.Reflection;
using System.Text.RegularExpressions;
class Launcher {
 const string Title="FACS Lab Workbench · 6.0 正式版";
 const string Key=@"PUBLIC_KEY";
 static string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FACS Lab Workbench 6");
 static string self=Assembly.GetExecutingAssembly().Location;
 static string here=Path.GetDirectoryName(self);
 static string folder=Path.Combine(root,"versions");
 static string current=Path.Combine(root,"current.txt");
 static string origin=Path.Combine(root,"source.txt");
 static string local=Path.Combine(root,"FACS Lab Workbench.exe");
 static string Read(string file){return File.Exists(file)?File.ReadAllText(file).Trim():"";}
 static void Write(string file,string data){
  string temp=file+"."+Guid.NewGuid().ToString("N");
  File.WriteAllText(temp,data);
  if(File.Exists(file))File.Replace(temp,file,null);else File.Move(temp,file);
 }
 static bool Ask(string text){return MessageBox.Show(text,Title,MessageBoxButtons.YesNo,MessageBoxIcon.Question)==DialogResult.Yes;}
 static void Note(string text){MessageBox.Show(text,Title,MessageBoxButtons.OK,MessageBoxIcon.Information);}
 static string Verify(string source){
  byte[] body=File.ReadAllBytes(Path.Combine(source,"release.txt"));
  byte[] sig=File.ReadAllBytes(Path.Combine(source,"release.sig"));
  using(var rsa=new RSACryptoServiceProvider()){
   rsa.PersistKeyInCsp=false;
   rsa.FromXmlString(Key);
   if(!rsa.VerifyData(body,"SHA256",sig))throw new Exception("更新签名无效，请重新获取原始安装包。");
  }
  string id=Encoding.UTF8.GetString(body).Trim();
  if(!Regex.IsMatch(id,@"^6\.0\.\d+\.\d+ [A-F0-9]{64}$"))throw new Exception("版本清单格式错误。");
  return id;
 }
 static ProcessStartInfo Info(string exe,string args,string wd){
  var psi=new ProcessStartInfo(exe,args);
  psi.WorkingDirectory=wd;psi.CreateNoWindow=true;psi.UseShellExecute=false;
  psi.RedirectStandardError=true;psi.StandardErrorEncoding=Encoding.UTF8;
  psi.EnvironmentVariables["PYTHONUTF8"]="1";
  return psi;
 }
 static string Python(){
  var paths=new System.Collections.Generic.List<string>();
  try{
   var list=Info("py.exe","-0p",Environment.SystemDirectory);
   list.RedirectStandardOutput=true;list.StandardOutputEncoding=Encoding.UTF8;
   using(var proc=Process.Start(list)){
    if(proc.WaitForExit(6000)){
     foreach(string line in proc.StandardOutput.ReadToEnd().Split('\n')){
      var m=Regex.Match(line,@"[A-Za-z]:\\.+?\\python\.exe",RegexOptions.IgnoreCase);
      if(m.Success)paths.Add(m.Value);
     }
    }
   }
  }catch(System.ComponentModel.Win32Exception){}
  foreach(string dir in Environment.GetEnvironmentVariable("PATH").Split(';')){
   if(dir.IndexOf("WindowsApps",StringComparison.OrdinalIgnoreCase)>=0||!Path.IsPathRooted(dir)||dir.StartsWith(@"\\"))continue;
   paths.Add(Path.Combine(dir,"python.exe"));
  }
  string missing=null;
  foreach(string name in paths){
   if(!File.Exists(name))continue;
   var pi=Info(name,"-B -c \"import sys;assert sys.version_info>=(3,11);import tkinter,openpyxl;assert openpyxl.__version__.startswith('3.1.')\"",Environment.SystemDirectory);
   try{
    using(var p=Process.Start(pi)){
     if(!p.WaitForExit(10000))continue;
     if(p.ExitCode==0)return name;
     missing=name;
    }
   }catch(System.ComponentModel.Win32Exception){}
  }
  if(missing!=null)throw new Exception("请检查 Python 3.11+、Tk 和 openpyxl 3.1.x。\\n"+missing);
  throw new Exception("未找到可用的 Python 3.11+。请先安装带 Tk 的 Python，然后重新运行。");
 }
 static void Run(string python,string wd,bool check){
  var pi=Info(python,"-B start.py"+(check?" --check":""),wd);
  string closed="FACS-CLOSED-"+Guid.NewGuid().ToString("N");
  if(!check)pi.EnvironmentVariables["FACS_CLOSED_SIGNAL"]=closed;
  using(var p=Process.Start(pi)){
   string last=""; string line;
   while((line=p.StandardError.ReadLine())!=null){if(!check&&line==closed)return;last+=line+"\n";if(last.Length>3000)last=last.Substring(last.Length-2400);}
   p.WaitForExit();
   if(p.ExitCode!=0)throw new Exception((last.Contains("openpyxl")?"请先在此 Python 环境安装 openpyxl。\n":"")+"Python 路径："+python+"\n"+last);
  }
 }
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out uint pid);
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window,int cmd);
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
 static bool FocusExisting(){
  try{
   string[] fields=Read(Path.Combine(root,"workbench-window.txt")).Split(' ');
   IntPtr window=new IntPtr(long.Parse(fields[1]));
   uint owner;
   if(GetWindowThreadProcessId(window,out owner)==0||owner!=uint.Parse(fields[0]))return false;
   using(var p=Process.GetProcessById((int)owner)){
    if(p.ProcessName!="chrome" && p.ProcessName!="msedge")return false;
   }
   if(IsIconic(window))ShowWindowAsync(window,9);
   return SetForegroundWindow(window);
  }catch{return false;}
 }
 static void Link(){
  try{
   dynamic w=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
   dynamic l=w.CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"FACS Workbench 6 正式版.lnk"));
   l.TargetPath=local;l.WorkingDirectory=root;l.IconLocation=local+",0";l.Save();
  }catch{Note("未能创建桌面快捷方式，请使用本机启动器。\n"+local);}
 }
 static string Install(string src,string python,string expected){
  var parts=Verify(src).Split(' ');
  if(parts[0]!=expected)throw new Exception("安装期间版本发生变化，请重试。");
  Directory.CreateDirectory(folder);
  string dest=Path.Combine(folder,parts[0]);
  byte[] bytes=File.ReadAllBytes(Path.Combine(src,"Workbench.zip"));
  using(var sha=SHA256.Create()){
   if(BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","")!=parts[1])throw new Exception("程序包校验失败，请重新解压原始安装包。");
  }
  string stage=Path.Combine(folder,"stage-"+Guid.NewGuid().ToString("N"));
  Directory.CreateDirectory(stage);
  using(var zip=new ZipArchive(new MemoryStream(bytes),ZipArchiveMode.Read)){
   foreach(var item in zip.Entries){
    var to=Path.GetFullPath(Path.Combine(stage,item.FullName));
    if(!to.StartsWith(stage+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||item.FullName.Contains(":"))throw new Exception("非法安装路径。");
    Directory.CreateDirectory(Path.GetDirectoryName(to));
    item.ExtractToFile(to);
   }
  }
  if(Read(Path.Combine(stage,"app","version.txt"))!=parts[0])throw new Exception("版本不一致。");
  Run(python,Path.Combine(stage,"app"),true);
  if(Directory.Exists(dest))dest+="-"+Guid.NewGuid().ToString("N").Substring(0,8);
  Directory.Move(stage,dest);
  if(!self.Equals(local,StringComparison.OrdinalIgnoreCase)){
   string replacement=local+"."+Guid.NewGuid().ToString("N");
   File.Copy(self,replacement);
   if(File.Exists(local))File.Replace(replacement,local,null);else File.Move(replacement,local);
  }
  Write(origin,src);
  Write(current,Path.GetFileName(dest));
  return Path.GetFileName(dest);
 }
 [STAThread] static int Main(){
  Application.EnableVisualStyles();
  using(var mutex=new Mutex(false,@"Local\HuibinoxFACSStable6")){
   try{
    bool locked;
    try{locked=mutex.WaitOne(0);}catch(AbandonedMutexException){locked=true;}
    while(!locked){
     for(int i=0;i<40&&!locked;i++){
      if(FocusExisting())return 0;
      try{locked=mutex.WaitOne(400);}catch(AbandonedMutexException){locked=true;}
     }
     if(!locked&&!Ask("工作台仍在启动或退出。继续等待并自动打开吗？取消只会停止本次等待。"))return 0;
    }
    string active=Read(current);
    bool setup=!self.Equals(local,StringComparison.OrdinalIgnoreCase);
    string python=Python();
    if(setup){
     var ver=Verify(here).Split(' ')[0];
     if(!Ask("安装 FACS Lab Workbench "+ver+" 正式版？\n\n安装位置："+root+"\n\n调用本机 Python，首次启动请选择共享数据目录。\n将创建正式版桌面快捷方式，启动时检查本安装目录的更新。\n不会修改 V5.5 或安装 Python。"))return 0;
     active=Install(here,python,ver);
     Link();
    }else{
     string src=Read(origin);
     if(src.Length>0){
      var check=Task.Run(()=>{try{return Verify(src).Split(' ')[0];}catch{return "";}});
      if(check.Wait(1500)&&check.Result!=""&&new Version(check.Result)>new Version(active.Split('-')[0])&&Ask("发现正式版更新 "+check.Result+"。现在安装吗？")){
       try{active=Install(src,python,check.Result);}catch(Exception ex){Note("更新失败，继续使用之前版本。\n"+ex.Message);}
      }
     }
    }
    if(!Regex.IsMatch(active,@"^6\.0\.\d+\.\d+(-[0-9a-f]{8})?$"))throw new Exception("找不到已安装的正式版。请重新运行安装包。");
    Run(python,Path.Combine(folder,active,"app"),false);
    return 0;
   }catch(Exception e){MessageBox.Show(e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
  }
 }
}
