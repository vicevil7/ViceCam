# Windows PowerShell 5.1; isolated review client, never touches existing ViceCam.
param([Parameter(Mandatory=$true)][string]$SiteJson,[Parameter(Mandatory=$true)][string]$HostPublicKey,[Parameter(Mandatory=$true)][string]$HostFingerprint)
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'ViceCam-Public-Review'
$src=Join-Path (Split-Path $PSScriptRoot -Parent) 'windows\ViceCam.cs'
function Need([bool]$ok,[string]$code){if(!$ok){throw $code}}
function Secret([string]$label){
    $s=Read-Host $label -AsSecureString
    Need ($s.Length -gt 0 -and $s.Length -le 256) 'INVALID_PASSWORD_LENGTH'
    $ptr=[Runtime.InteropServices.Marshal]::SecureStringToGlobalAllocUnicode($s);$buf=New-Object byte[] ($s.Length*2)
    try{[Runtime.InteropServices.Marshal]::Copy($ptr,$buf,0,$buf.Length);return [Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($buf,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser))}
    finally{[Array]::Clear($buf,0,$buf.Length);[Runtime.InteropServices.Marshal]::ZeroFreeGlobalAllocUnicode($ptr);$s.Dispose()}
}
try{
    Need (!(Test-Path -LiteralPath $root)) 'EXISTING_REVIEW_INSTALLATION_REFUSED'
    Need (@(Get-Process -Name ViceCam -ErrorAction SilentlyContinue).Count -eq 0) 'CLOSE_VICECAM_FIRST'
    Need ($env:LOCALAPPDATA -and !( (Get-Item -LiteralPath $env:LOCALAPPDATA -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) 'UNSAFE_LOCALAPPDATA'
    $cfg=Get-Content -LiteralPath $SiteJson -Raw | ConvertFrom-Json
    Need ($cfg.ssh_user -ceq 'vicecam-public' -and @($cfg.PSObject.Properties).Count -eq 4) 'DEDICATED_ACCOUNT_REQUIRED'
    Need ($cfg.ssh_host -cmatch '\A[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?\z' -and $cfg.ssh_host.Length -le 253) 'SSH_HOST_INVALID'
    Need ($cfg.https_host -cmatch '\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net\z' -and $cfg.https_host.Length -le 253) 'HTTPS_HOST_INVALID'
    Need ($cfg.tapo_user -cmatch '\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\z') 'TAPO_USER_INVALID'
    $keygen=Join-Path $env:WINDIR 'System32\OpenSSH\ssh-keygen.exe';Need (Test-Path -LiteralPath $keygen -PathType Leaf) 'OPENSSH_MISSING'
    $line=(Get-Content -LiteralPath $HostPublicKey -Raw).Trim();Need ($line -cmatch '\Assh-ed25519 ([A-Za-z0-9+/=]+)(?: [^\r\n]*)?\z') 'HOST_PUBLIC_KEY_INVALID';$hostBlob=$Matches[1]
    $fp=(& $keygen -lf $HostPublicKey -E sha256 | Out-String).Trim();Need ($LASTEXITCODE -eq 0 -and $HostFingerprint -cmatch '\ASHA256:[A-Za-z0-9+/]{43}\z' -and ($fp -split '\s+')[1] -ceq $HostFingerprint) 'HOST_FINGERPRINT_MISMATCH'
    $framework=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319';if(!(Test-Path -LiteralPath (Join-Path $framework 'csc.exe'))){$framework=Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319'}
    $csc=Join-Path $framework 'csc.exe';Need (Test-Path -LiteralPath $csc -PathType Leaf) 'COMPILER_MISSING';Add-Type -AssemblyName System.Security
    $null=New-Item -ItemType Directory -Path $root
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl=Get-Acl -LiteralPath $root;$acl.SetOwner($sid);$acl.SetSecurityDescriptorSddlForm(('D:P(A;OICI;FA;;;'+$sid.Value+')(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'),[Security.AccessControl.AccessControlSections]::Access);Set-Acl -LiteralPath $root -AclObject $acl
    $acl=Get-Acl -LiteralPath $root;Need ($acl.AreAccessRulesProtected -and $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -eq $sid.Value) 'ACL_ROOT_INVALID'
    $sshDir=Join-Path $root 'ssh-restricted';$null=New-Item -ItemType Directory -Path $sshDir
    $utf8=New-Object Text.UTF8Encoding($false)
    $id=Join-Path $sshDir 'id_ed25519'
    $proc=Start-Process -FilePath $keygen -ArgumentList ('-q -t ed25519 -N "" -f "'+$id+'" -C vicecam-public-review') -Wait -PassThru -NoNewWindow
    Need ($proc.ExitCode -eq 0 -and (Test-Path -LiteralPath $id) -and (Test-Path -LiteralPath ($id+'.pub'))) 'KEY_GENERATION_FAILED'
    [IO.File]::WriteAllText((Join-Path $sshDir 'ssh_config'),"# ViceCam 30F`n",$utf8)
    [IO.File]::WriteAllText((Join-Path $sshDir 'known_hosts'),($cfg.ssh_host+' ssh-ed25519 '+$hostBlob+"`n"),$utf8)
    $pub=(Get-Content -LiteralPath ($id+'.pub') -Raw).Trim();Need ($pub -cmatch '\Assh-ed25519 ([A-Za-z0-9+/=]+)(?: [^\r\n]*)?\z') 'PUBLIC_KEY_INVALID';[IO.File]::WriteAllText((Join-Path $sshDir 'verified.txt'),$Matches[1]+"`n",$utf8)
    [IO.File]::WriteAllText((Join-Path $root 'site.json'),($cfg | ConvertTo-Json -Compress),$utf8)
    $cred=@{version=2;nvr=(Secret 'NVR read-only password');tapo=(Secret 'Tapo read-only password')}
    [IO.File]::WriteAllText((Join-Path $root 'camera-credentials.dpapi.json'),($cred|ConvertTo-Json -Compress),$utf8);$cred=$null
    $built=Join-Path $root 'ViceCam.exe'
    $argsC=@('/nologo','/target:winexe','/optimize+','/platform:anycpu','/codepage:65001',('/out:'+$built),'/r:System.dll','/r:System.Core.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll','/r:System.Security.dll','/r:System.Web.Extensions.dll',$src)
    & $csc @argsC;Need ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $built)) 'COMPILE_FAILED'
    $test=Start-Process -FilePath $built -ArgumentList '--verify-history-ui' -PassThru -Wait;Need ($test.ExitCode -eq 0) 'HISTORY_SELFTEST_FAILED'
    @{result='STAGED_NOT_CONNECTED';public_key=($id+'.pub');executable=$built;production_modified=$false}|ConvertTo-Json -Compress
}catch{ @{result='ERROR';error=$_.Exception.Message;partial_stage_may_exist=$true;production_modified=$false}|ConvertTo-Json -Compress;exit 1 }
