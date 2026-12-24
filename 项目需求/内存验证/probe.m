#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <libproc.h>
@interface Rows : NSObject<NSTableViewDataSource,NSTableViewDelegate,WKNavigationDelegate>
@end
static NSString *cell(NSInteger r,NSInteger c){return [NSString stringWithFormat:@"item %ld-%ld",(long)r,(long)c];}
@implementation Rows
- (NSInteger)numberOfRowsInTableView:(NSTableView*)t{return 100;}
- (NSView*)tableView:(NSTableView*)t viewForTableColumn:(NSTableColumn*)c row:(NSInteger)r {
 NSTextField *v=[t makeViewWithIdentifier:@"cell" owner:nil];
 if(!v){v=[NSTextField labelWithString:@""];v.identifier=@"cell";}
 v.stringValue=cell(r,c.identifier.integerValue);return v;
}
- (void)webView:(WKWebView*)v didFinishNavigation:(WKNavigation*)n {
 [v takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *image,NSError*err){
 if(!image)exit(3); puts("ready");fflush(stdout);}];}
@end
int main(int argc,char**argv){@autoreleasepool{
 if(argc<2)return 1;
 if(!strcmp(argv[1],"mem")){
 for(int i=2;i<argc;i++){struct rusage_info_v2 u={0};
 if(proc_pid_rusage(atoi(argv[i]),RUSAGE_INFO_V2,(rusage_info_t*)&u))return 2;
 printf("%llu\n",u.ri_phys_footprint);}return 0;}
 [NSApplication sharedApplication];[NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];[NSApp finishLaunching];
 NSRect frame=NSMakeRect(0,0,1100,720);
 __attribute__((objc_precise_lifetime)) NSWindow*w=[[NSWindow alloc]initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO];
 __attribute__((objc_precise_lifetime)) Rows *rows=[Rows new];
 if(!strcmp(argv[1],"native")){
 NSScrollView*s=[[NSScrollView alloc]initWithFrame:frame];NSTableView*t=[[NSTableView alloc]initWithFrame:frame];t.rowHeight=28;t.headerView=nil;
 for(int c=0;c<10;c++){NSTableColumn*col=[[NSTableColumn alloc]initWithIdentifier:@(c).stringValue];col.width=105;[t addTableColumn:col];}
 t.delegate=rows;t.dataSource=rows;s.documentView=t;w.contentView=s;[t reloadData];[t layoutSubtreeIfNeeded];
 @autoreleasepool {NSBitmapImageRep *rep=[s bitmapImageRepForCachingDisplayInRect:s.bounds];
 [s cacheDisplayInRect:s.bounds toBitmapImageRep:rep];if(!rep||!t.subviews.count)exit(4);}
 puts("ready");fflush(stdout);
 }else{
 WKWebView*v=[[WKWebView alloc]initWithFrame:frame];w.contentView=v;v.navigationDelegate=rows;
 NSMutableString*h=[NSMutableString stringWithString:@"<style>td{width:105px;height:28px;font:13px system-ui}</style><table>"];
 for(int r=0;r<100;r++){[h appendString:@"<tr>"];for(int c=0;c<10;c++)[h appendFormat:@"<td>%@</td>",cell(r,c)];[h appendString:@"</tr>"];}
 [h appendString:@"</table>"];[v loadHTMLString:h baseURL:nil];}
 [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:12]];
}return 0;}
