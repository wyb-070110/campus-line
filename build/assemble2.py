import sys
t=open(sys.argv[1]).read()
for key,f in (('/*DATA*/',sys.argv[2]),('/*BASE*/',sys.argv[3]),('/*ZONES*/',sys.argv[4])):
    t=t.replace(key,open(f).read().replace('</','<\\/'),1)
open(sys.argv[5],'w').write(t)
