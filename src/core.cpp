#include <cstdint>
#include <algorithm>
#include <span>
// Linux /proc/stat: user, nice, system, idle, iowait, irq, softirq, steal.
extern "C" double cpu_usage(const uint64_t *before,const uint64_t *after) {
    auto a=std::span(before,8),b=std::span(after,8);
    double total=0,idle=0;
    for(size_t i=0;i<a.size();++i){
        if(b[i]<a[i]) return -1;
        double d=b[i]-a[i];
        total+=d;
        if(i==3||i==4)idle+=d;
    }
    return total?100*(total-idle)/total:-1;
}
extern "C" double byte_rate(uint64_t prev,uint64_t now,double seconds) {
    return seconds>0 && now>=prev?(now-prev)/seconds:-1;
}
