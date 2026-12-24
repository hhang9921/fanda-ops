import subprocess as sp, time,tempfile,os,statistics,select
os.chdir(os.path.dirname(os.path.abspath(__file__)))
def helpers():
 return {line.split()[0]:line.split()[-1].split('.')[-1] for line in sp.check_output(['ps','-axo','pid,comm'],text=True).splitlines() if '/MacOS/com.apple.WebKit.' in line}
with tempfile.TemporaryDirectory() as d:
 exe=d+'/probe'
 sp.check_call(['clang','-O2','-fobjc-arc','-framework','Cocoa','-framework','WebKit','probe.m','-o',exe])
 print('run,mode,host_MiB,helpers_MiB,total_MiB',flush=True)
 for i in range(3):
  for mode in ('native','web'):
   old=helpers()
   p=sp.Popen([exe,mode],stdout=sp.PIPE)
   try:
    assert select.select([p.stdout],[],[],9)[0] and p.stdout.readline().strip()==b'ready'
    time.sleep(2)
    hs={k:v for k,v in helpers().items() if k not in old}
    assert (not hs if mode=='native' else sorted(hs.values())==['GPU','Networking','WebContent']),hs
    vals=[int(x)/1048576 for x in sp.check_output([exe,'mem',str(p.pid),*hs]).split()]
    print(i+1,mode,round(vals[0],2),round(sum(vals[1:]),2),round(sum(vals),2),sep=',',flush=True)
   finally:
    p.terminate();p.wait()
   time.sleep(.5)
