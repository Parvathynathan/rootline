# Installs, updates and looks after Rootline on Windows with Docker Desktop. Works in Windows PowerShell 5.1 and later.
# Keep this file plain ASCII: PowerShell 5.1 misreads anything else.
param([Parameter(Position = 0)][string]$Command = 'help', [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest = @())

$Usage = @'
rootline install          Install, or update when a newer package is unpacked (run it from the package)
rootline status           Is everything running, which version, when was the last backup
rootline link             Show the address, and the setup link if setup is not finished
rootline address          Change the name or address people use
rootline backup           Make a backup now
rootline backups          List the backups
rootline restore NAME     Go back to a backup
rootline password EMAIL   Set a new password for someone who is locked out
rootline restart | stop | start
rootline support          Collect logs in one file to send to your supplier
rootline uninstall        Stop and remove the program. Data and backups stay.
'@
$ErrorActionPreference = 'Stop'
if (-not $Rest) { $Rest = @() }
$Here = $PSScriptRoot
if ($env:ROOTLINE_HOME) { $HomeDir = $env:ROOTLINE_HOME } else { $HomeDir = Join-Path $HOME 'Rootline' }
$ConfigDir = Join-Path $HomeDir 'config'
$BackupDir = Join-Path $HomeDir 'backups'
$EnvFile = Join-Path $ConfigDir 'rootline.env'
$CurrentFile = Join-Path $HomeDir 'current'
$UpdateLog = Join-Path $HomeDir 'update.log'
$Certificate = Join-Path $HomeDir 'rootline-certificate.crt'

function Stop-With([string]$Text) { Write-Host ''; Write-Host $Text -ForegroundColor Red; exit 1 }
function Write-Ascii([string]$Path, [string]$Text) { [IO.File]::WriteAllText($Path, $Text) }
function Get-Current { if (Test-Path $CurrentFile) { (Get-Content $CurrentFile -TotalCount 1).Trim() } else { '' } }
function Get-Setting([string]$Name) {
    $line = Get-Content $EnvFile | Where-Object { $_ -like "$Name=*" } | Select-Object -Last 1
    if ($line) { $line.Substring($Name.Length + 1) } else { '' }
}
# Docker writes progress to its error stream, which PowerShell 5.1 would otherwise treat as a failure. Only the exit code counts.
function Invoke-Docker([string[]]$Arguments, [string]$Log) {
    $ErrorActionPreference = 'Continue'
    if ($Log) { & docker @Arguments 2>&1 | ForEach-Object { "$_" } | Out-File -FilePath $Log -Append -Encoding utf8 }
    else { & docker @Arguments }
}
function Get-ComposeArgs([string]$Version) {
    '--project-directory', $HomeDir, '--env-file', $EnvFile, '-f', (Join-Path (Join-Path (Join-Path $HomeDir 'releases') $Version) 'compose.yml')
}
function Invoke-Compose([string]$Version, [string[]]$Arguments, [string]$Log) { Invoke-Docker -Arguments (@('compose') + (Get-ComposeArgs $Version) + $Arguments) -Log $Log }
function Start-Version([string]$Version, [string]$Log) {
    if ($env:ROOTLINE_WAIT) { $wait = $env:ROOTLINE_WAIT } else { $wait = '600' }
    Invoke-Compose $Version @('up', '-d', '--remove-orphans', '--wait', '--wait-timeout', $wait) $Log
    $script:Started = ($LASTEXITCODE -eq 0)
}
function Test-Busy([int]$Port) {
    $c = New-Object Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $Port); $true } catch { $false } finally { $c.Dispose() }
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Stop-With 'Docker Desktop is not installed. Get it from https://docs.docker.com/desktop/setup/install/windows-install/ and run this again.' }
    Invoke-Docker @('info') $NoLog
    if ($LASTEXITCODE -ne 0) { Stop-With 'Docker is not running. Start Docker Desktop, wait until it says it is running, and try again.' }
}

function Save-Certificate {
    if (Test-Path $Certificate) { Remove-Item $Certificate }
    if ((Get-Setting 'ROOTLINE_ACCESS') -eq 'network') { Invoke-Compose (Get-Current) @('cp', 'web:/data/caddy/pki/authorities/local/root.crt', $Certificate) $NoLog }
}

function Show-Link {
    $url = Get-Setting 'ROOTLINE_URL'
    $state = Invoke-Compose (Get-Current) @('exec', '-T', 'app', 'python', '-m', 'app.workspace', 'status')
    Write-Host ''
    if ("$state".Trim() -eq 'setup-needed') {
        Write-Host 'Last step. Open this link in a browser and create the administrator account:'
        Write-Host ''; Write-Host "  $url/setup#$(Get-Setting 'ROOTLINE_SETUP_CODE')" -ForegroundColor Cyan; Write-Host ''
        Write-Host 'Do not share the link. It stops working once the account exists.'
    }
    else { Write-Host "Open Rootline at:  $url" -ForegroundColor Cyan }
    if ((Get-Setting 'ROOTLINE_ACCESS') -eq 'network') {
        Write-Host ''; Write-Host "Browsers warn about the connection until a computer trusts this server's certificate."
        Write-Host 'Install this file on each computer that will use Rootline (the guide shows how):'; Write-Host "  $Certificate"
    }
}

function Set-Address([string]$Version, [string[]]$Answers) {
    $http = 80; $https = 443
    if (Test-Path $EnvFile) { $http = Get-Setting 'HTTP_PORT'; $https = Get-Setting 'HTTPS_PORT' }
    elseif ((Test-Busy 80) -or (Test-Busy 443)) {
        $http = 8080; $https = 8443
        if ((Test-Busy 8080) -or (Test-Busy 8443)) { Stop-With 'Ports 80 or 443, and 8080 or 8443, are used by other programs on this computer. Free one pair and try again.' }
        Write-Host "Another program on this computer uses port 80 or 443, so Rootline will use $https."
    }
    $ip = ''
    try {
        $u = New-Object Net.Sockets.UdpClient
        $u.Connect('192.0.2.1', 9)  # picks the address this computer uses on the network; nothing is sent
        $ip = $u.Client.LocalEndPoint.Address.ToString(); $u.Dispose()
    }
    catch { $ip = '' }
    $run = @('run', '--rm', '-i')
    if (-not [Console]::IsInputRedirected) { $run += '-t' }
    $run += @('--network', 'none', '--user', '0', '-v', "${ConfigDir}:/config", "rootline-app:$Version", 'python', '-m', 'app.configure', '/config',
        '--suggest', "$([Net.Dns]::GetHostName()),$ip", '--http-port', "$http", '--https-port', "$https") + $Answers
    $ErrorActionPreference = 'Continue'
    & docker @run  # not piped: PowerShell would hold back a question until its line ends
    if ($LASTEXITCODE -ne 0) { Stop-With 'The settings were not saved. Run the command again.' }
}

function Test-Package {
    foreach ($line in Get-Content (Join-Path $Here 'SHA256SUMS')) {
        $hash, $file = $line -split '\s+\*?', 2
        $path = Join-Path $Here $file
        if (-not (Test-Path $path) -or (Get-FileHash $path -Algorithm SHA256).Hash -ne $hash) { return $false }
    }
    $true
}

function Restart-Old([string]$Version) {
    Write-Host "Starting version $Version again."
    Start-Version $Version $UpdateLog
    if (-not $Started) { Stop-With "Version $Version did not start either. Run 'rootline support' and contact your supplier. Your backups are in $BackupDir." }
}

function Install-Rootline([string[]]$Answers) {
    $images = Join-Path $Here 'images.tar.gz'
    if (-not (Test-Path $images)) { Stop-With 'Run this from the unpacked Rootline package: double-click Install.cmd.' }
    $new = (Get-Content (Join-Path $Here 'VERSION') -TotalCount 1).Trim(); $old = Get-Current
    if ($old -and ([version]$old -gt [version]$new)) { Stop-With "Version $old is installed, and this package is the older version $new. Nothing was changed." }
    Write-Host 'Checking the package...'
    if (-not (Test-Package)) { Stop-With 'The package is damaged. Download or copy it again. Nothing was changed.' }
    Write-Host "Loading version $new. This takes a few minutes..."
    Invoke-Docker @('load', '-q', '-i', $images) $NoLog
    if ($LASTEXITCODE -ne 0) { Stop-With 'Docker could not load the program. Check that the disk has at least 5 GB free. Nothing was changed.' }
    $release = Join-Path (Join-Path $HomeDir 'releases') $new
    foreach ($d in $ConfigDir, $BackupDir, $release) { New-Item -ItemType Directory -Force $d | Out-Null }
    Copy-Item (Join-Path $Here 'compose.yml'), (Join-Path $Here 'backup.sh') $release -Force

    if (-not $old) {
        if (-not (Test-Path $EnvFile)) { Set-Address $new $Answers }
        Write-Host 'Starting. The first start can take a minute...'
        $log = Join-Path $HomeDir 'install.log'
        Start-Version $new $log
        if (-not $Started) { Stop-With "Rootline did not start. The messages are in $log. After fixing the cause, run the installer again." }
    }
    elseif ($old -eq $new) {
        Write-Host "Version $new is already installed. Starting it again..."
        Start-Version $new $UpdateLog
        if (-not $Started) { Stop-With "Rootline did not start. See $UpdateLog." }
    }
    else {
        Write-Host "Updating from $old to $new. Rootline is unavailable for a few minutes, and its data is backed up first."
        Invoke-Compose $old @('stop', 'app', 'web') $NoLog
        $name = "$(Invoke-Compose $old @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'now', "before-$new") | Select-Object -Last 1)".Trim()
        if ($LASTEXITCODE -ne 0 -or -not $name) { Restart-Old $old; Stop-With 'The backup failed, so the update was not started.' }
        Start-Version $new $UpdateLog
        if (-not $Started) {
            Write-Host "Version $new did not start. Going back to $old."
            Invoke-Compose $new @('logs', '--no-color', '--tail', '500') $UpdateLog
            Invoke-Compose $new @('stop', 'app', 'web', 'backup') $NoLog
            Invoke-Compose $old @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'restore', $name) $UpdateLog
            if ($LASTEXITCODE -ne 0) { Stop-With "The data could not be put back automatically. The backup $name is safe. Run 'rootline support' and contact your supplier." }
            Restart-Old $old
            Remove-Item $release -Recurse -Force
            Stop-With "The update to $new failed. Rootline is running version $old again, with all its data. Send $UpdateLog to your supplier."
        }
    }
    Write-Ascii $CurrentFile "$new`n"
    foreach ($f in 'rootline.ps1', 'rootline.cmd') { Copy-Item (Join-Path $Here $f) $HomeDir -Force }
    if ($old -and $old -ne $new) {
        # Keep the running version and the one before it.
        foreach ($d in Get-ChildItem (Join-Path $HomeDir 'releases') -Directory) {
            if ($d.Name -ne $new -and $d.Name -ne $old) {
                Invoke-Docker @('rmi', "rootline-app:$($d.Name)", "rootline-db:$($d.Name)", "rootline-web:$($d.Name)") $NoLog
                Remove-Item $d.FullName -Recurse -Force
            }
        }
    }
    Save-Certificate
    Write-Host ''; Write-Host "Rootline $new is running." -ForegroundColor Green
    Show-Link
}

function Restore-Backup([string]$Name, [string]$Yes) {
    if (-not $Name) { Stop-With "Which backup? Run 'rootline backups' to see their names." }
    if ($Yes -ne '--yes') {
        Write-Host "This replaces everything in Rootline with the backup $Name. What is there now is backed up first."
        if ((Read-Host 'Type yes to continue') -ne 'yes') { Stop-With 'Nothing was changed.' }
    }
    $v = Get-Current
    Invoke-Compose $v @('stop', 'app', 'web') $NoLog
    Invoke-Compose $v @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'now', 'before-restore') $NoLog
    if ($LASTEXITCODE -ne 0) { Start-Version $v $NoLog; Stop-With 'The present data could not be backed up, so nothing was changed.' }
    Invoke-Compose $v @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'restore', $Name)
    if ($LASTEXITCODE -ne 0) { Start-Version $v $NoLog; Stop-With 'Rootline is running again with the data it had.' }
    Start-Version $v $NoLog
    if (-not $Started) { Stop-With "The backup is loaded, but Rootline did not start. Run 'rootline support'." }
    Save-Certificate
    Write-Host 'Rootline is running again.'
}

function Show-Status {
    Write-Output "Version $(Get-Current) at $(Get-Setting 'ROOTLINE_URL')", ''
    Invoke-Compose (Get-Current) @('ps', '--format', 'table {{.Service}}\t{{.Status}}')
    Write-Output '', 'Latest backups:'
    Invoke-Compose (Get-Current) @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'list') | Select-Object -First 3
}

function Save-Support {
    $out = Join-Path $HomeDir "support-$(Get-Date -Format 'yyyyMMdd-HHmm').txt"
    "$(Get-Date)  $([Environment]::OSVersion.VersionString)", (Show-Status) | Out-File $out -Encoding utf8
    Invoke-Docker @('version') $out
    Invoke-Compose (Get-Current) @('logs', '--no-color', '--tail', '3000') $out
    if (Test-Path $UpdateLog) { Get-Content $UpdateLog | Out-File $out -Append -Encoding utf8 }
    Write-Host "Saved $out"; Write-Host 'It holds program logs, not passwords. Device names and addresses can appear in it.'
}

$NoLog = Join-Path ([IO.Path]::GetTempPath()) 'rootline-last.log'
if ($Command -in 'help', '-h', '--help') { $Usage; exit }
Assert-Docker
$v = Get-Current
if ($Command -ne 'install' -and -not $v) { Stop-With 'Rootline is not installed yet.' }
switch ($Command) {
    'install' { Install-Rootline $Rest }
    'status' { Show-Status }
    'link' { Show-Link }
    'address' {
        Set-Address $v $Rest
        Invoke-Compose $v @('up', '-d', '--force-recreate', '--wait', 'web') $NoLog
        if ($LASTEXITCODE -ne 0) { Stop-With "The web server did not start. Run 'rootline support'." }
        Save-Certificate; Show-Link
    }
    'backup' {
        $name = Invoke-Compose $v @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'now') | Select-Object -Last 1
        if ($LASTEXITCODE -ne 0) { Stop-With 'The backup failed. Check that the disk is not full.' }
        $folder = Get-Setting 'BACKUP_FOLDER'; if (-not $folder) { $folder = $BackupDir }
        Write-Host "Saved $name in $folder"
    }
    'backups' { Invoke-Compose $v @('--progress', 'quiet', 'run', '--rm', '-T', 'backup', 'list') }
    'restore' { Restore-Backup $Rest[0] $Rest[1] }
    'password' {
        if (-not $Rest) { Stop-With 'Whose password? Give their email address.' }
        Invoke-Compose $v @('exec', 'app', 'python', '-m', 'app.workspace', 'password', $Rest[0])
    }
    'restart' {
        Invoke-Compose $v @('up', '-d', '--force-recreate', '--wait', 'app', 'web') $NoLog
        if ($LASTEXITCODE -ne 0) { Stop-With "Rootline did not start. Check your last change in $ConfigDir, or run 'rootline support'." }
        Write-Host 'Rootline is running.'
    }
    'stop' { Invoke-Compose $v @('stop') $NoLog; Write-Host "Stopped. Machines are not being watched until you run 'rootline start'." }
    'start' { Start-Version $v $NoLog; if (-not $Started) { Stop-With "Rootline did not start. Run 'rootline support'." }; Write-Host 'Rootline is running.' }
    'support' { Save-Support }
    'uninstall' { Invoke-Compose $v @('down') $NoLog; Write-Host "Removed. Your data is still here. To install again, run the installer from a package." }
    default { $Usage; exit 1 }
}
