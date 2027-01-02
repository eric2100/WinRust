param(
    [Parameter(Mandatory=$true)][string]$Installer,
    [Parameter(Mandatory=$true)][ValidateSet('before','after')][string]$Variant,
    [Parameter(Mandatory=$true)][string]$Evidence
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'This smoke test is for an isolated Windows GitHub-hosted runner only.'
}
# This test deliberately uses only the CI stub build, whose payload cannot start a real topbar.
if ($env:WINRUST_STUB_PAYLOAD -ne '1') { throw 'Stub payload mode must be selected.' }
if (!(Test-Path -LiteralPath $Installer)) { throw "Installer missing: $Installer" }
if (Get-Process -Name topbar -ErrorAction SilentlyContinue) { throw 'Unexpected running topbar' }
[void][IO.Directory]::CreateDirectory($Evidence)
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

public static class TrialUi {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left,Top,Right,Bottom; }
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr wnd, out Rect r);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr wnd);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr wnd);
    [DllImport("user32.dll")] public static extern bool UpdateWindow(IntPtr wnd);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr wnd, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] public static extern IntPtr GetDC(IntPtr wnd);
    [DllImport("user32.dll")] public static extern int ReleaseDC(IntPtr wnd, IntPtr dc);
    [DllImport("gdi32.dll")] public static extern bool BitBlt(IntPtr dst, int x,int y,int w,int h,IntPtr src,int sx,int sy,uint rop);
    [DllImport("user32.dll",SetLastError=true)]
    static extern IntPtr SendMessageTimeout(IntPtr wnd,uint msg,IntPtr wp,IntPtr lp,uint flags,uint timeout,out IntPtr result);
    public static void Send(IntPtr wnd,uint msg,int wp,int lp) {
        IntPtr ignored;
        if(SendMessageTimeout(wnd,msg,(IntPtr)wp,(IntPtr)lp,2,5000,out ignored)==IntPtr.Zero)
            throw new Exception("Window did not process message "+msg.ToString("X"));
    }
    public static void Click(IntPtr wnd,double x,double y) {
        Rect r;
        if(!GetClientRect(wnd,out r) || r.Right<=0 || r.Bottom<=0) throw new Exception("No client area");
        double s=r.Right/980.0; // source logically defines a 980 pixel width
        int xx=(int)Math.Round(x*s), yy=(int)Math.Round(y*s);
        Send(wnd,0x0202,0,xx|(yy<<16)); // actual window WM_LBUTTONUP; no physical pointer movement
        UpdateWindow(wnd);
    }
    public static bool Capture(IntPtr wnd, string path) {
        Rect r;
        if(!GetClientRect(wnd,out r)||r.Right<=0||r.Bottom<=0) return false;
        using(Bitmap b=new Bitmap(r.Right,r.Bottom,PixelFormat.Format24bppRgb)) {
            using(Graphics g=Graphics.FromImage(b)) {
                IntPtr dst=g.GetHdc();
                try {
                    bool ok=PrintWindow(wnd,dst,1);
                    if(!ok) {
                        IntPtr src=GetDC(wnd); if(src==IntPtr.Zero) return false;
                        try { if(!BitBlt(dst,0,0,r.Right,r.Bottom,src,0,0,0x00CC0020)) return false; }
                        finally { ReleaseDC(wnd,src); }
                    }
                } finally { g.ReleaseHdc(dst); }
            }
            // Reject uniform/blank captures; a screenshot alone is not a functional assertion.
            Color first=b.GetPixel(0,0); bool nonuniform=false;
            for(int y=10;y<b.Height&&!nonuniform;y+=12)
                for(int x=10;x<b.Width&&!nonuniform;x+=12)
                    nonuniform=b.GetPixel(x,y).ToArgb()!=first.ToArgb();
            if(!nonuniform) return false;
            b.Save(path,ImageFormat.Png); return true;
        }
    }
}
'@ -ReferencedAssemblies System.Drawing
[void][TrialUi]::SetProcessDPIAware()
function Wait-Window($proc) {
    for($i=0;$i -lt 80;$i++) {
        $proc.Refresh()
        if($proc.HasExited){ throw "Installer exited before showing UI ($($proc.ExitCode))" }
        if($proc.MainWindowHandle -ne [IntPtr]::Zero -and [TrialUi]::IsWindow($proc.MainWindowHandle)) { return $proc.MainWindowHandle }
        Start-Sleep -Milliseconds 250
    }
    throw 'No visible installer HWND: runner may lack an interactive desktop.'
}
function Save-Evidence([IntPtr]$h, [string]$name) {
    $path=Join-Path $Evidence "$Variant-$name.png"
    if([TrialUi]::Capture($h,$path)) { Write-Host "Captured $path" }
    else { Write-Warning "Could not capture nonblank $Variant-$name.png (functional HWND check still required)." }
}
function Try-Case([string]$name, [bool]$selected) {
    # Do not use a target\release path or copy a real bundled payload into the fixture.
    $p=Start-Process -FilePath $Installer -PassThru
    try {
        $h=Wait-Window $p
        # Explicitly select taskbar via Balanced, switch to the real List page,
        # then, for the negative case, scroll and click the actual topbar toggle.
        [TrialUi]::Click($h, 215, 22)
        [TrialUi]::Click($h, 901, 22)
        [TrialUi]::Send($h,0x0100,0x22,0) # PageDown moves down 260 logical px
        [void][TrialUi]::UpdateWindow($h)
        Start-Sleep -Milliseconds 300
        Save-Evidence $h "$name-selected"
        if(!$selected) {
            # At this exact source revision the Apps section has six 62-px rows.
            # After one PageDown, topbar (third Replacement row) has mid-y 398.
            [TrialUi]::Click($h, 890, 398)
            Start-Sleep -Milliseconds 300
            Save-Evidence $h "$name-unselected"
        }
        if([TrialUi]::IsIconic($h)){throw 'Unexpected minimization before trial link click'}
        [TrialUi]::Click($h, 80, 684) # footer trial link
        Start-Sleep -Milliseconds 500
        $launched=[TrialUi]::IsIconic($h)  # the production handler minimizes only after Command::spawn succeeds
        $expect = ($Variant -eq 'before') -or $selected
        Write-Host "variant=$Variant case=$name selected=$selected minimized=$launched expected=$expect"
        if($launched -ne $expect){throw "Unexpected trial activation in $Variant / $name"}
        if(Get-Process -Name topbar -ErrorAction SilentlyContinue){throw 'A real topbar started; fixture is unsafe'}
        if(!$launched){Save-Evidence $h "$name-after-click"}
    } finally {
        # Only stop this exact test fixture process and any exact child process using the same exe.
        $children=Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.Id)" -ErrorAction SilentlyContinue
        foreach($child in $children) {
            if($child.ExecutablePath -eq $Installer) {
                Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            }
        }
        if(!$p.HasExited){Stop-Process -Id $p.Id -ErrorAction SilentlyContinue}
    }
}
Try-Case 'deselected' $false
Try-Case 'selected' $true
Write-Host "Installer GUI smoke ($Variant) passed. A stub payload was used; no live taskbar replacement or restore was attempted."
