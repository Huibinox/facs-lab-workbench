param([string]$version='6.0.1.0')
$ErrorActionPreference='Stop'
python package.py $version
if ($LASTEXITCODE) {throw 'build failed'}
$rsa=[Security.Cryptography.RSACryptoServiceProvider]::new(3072)
$rsa.PersistKeyInCsp=$false
$scope=[Security.Cryptography.DataProtectionScope]::CurrentUser
$k=Join-Path $pwd "stable-signing.dpapi"
if(Test-Path $k){$rsa.ImportCspBlob([Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($k),$null,$scope))}else{[IO.File]::WriteAllBytes($k,[Security.Cryptography.ProtectedData]::Protect($rsa.ExportCspBlob($true),$null,$scope))}
[IO.File]::WriteAllBytes("$pwd/release/release.sig",$rsa.SignData([IO.File]::ReadAllBytes("$pwd/release/release.txt"),"SHA256"))
(Get-Content 'Launcher.cs' -Raw).Replace('PUBLIC_KEY',$rsa.ToXmlString($false)) | Set-Content 'buildlauncher.cs' -Encoding utf8BOM
$rsa.Dispose()
& 'C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe' /nologo /target:winexe /win32icon:facs.ico /out:release/FACS-Setup.exe /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll /reference:Microsoft.CSharp.dll buildlauncher.cs
if($LASTEXITCODE){throw 'csc failed'}
Get-ChildItem release | Select-Object Name,Length
