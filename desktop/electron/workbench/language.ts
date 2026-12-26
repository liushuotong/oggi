import {I18nLabelDefaults} from 'flexlayout-react'

const labels={
 'close.tab':'关闭标签','pinned.tab':'已固定','rename.tab':'重命名标签','close.tabset':'关闭标签组',
 'active.tabset':'当前标签组','move.tabset':'移动标签组','move.tabs (?)':'移动标签（?）',
 'move.group (?)':'移动分组（?）','maximize.tabset':'最大化','restore.tabset':'还原',
 'popout.tab':'移到独立窗口','popout.tab.float':'浮动标签','popout.float.to.window':'移到独立窗口',
 'dock.float.to.layout':'拖入其他窗口','dock.float.tabs (?)':'停靠标签（?）','overflow.menu.tooltip':'隐藏的标签',
 'splitter':'调整大小','error.rendering.component':'无法显示此模块','error.rendering.component.retry':'重试',
 'popout.window.name':'独立窗口','menu.rename':'重命名','menu.pin':'固定','menu.unpin':'取消固定',
 'menu.popout':'移到独立窗口','menu.float':'浮动','menu.popout.tabset':'在独立窗口打开标签组',
 'menu.float.tabset':'浮动标签组','menu.maximize':'最大化','menu.restore':'还原','menu.overlay':'覆盖',
 'menu.split':'拆分','menu.close.all':'全部关闭','menu.close.right':'关闭右侧标签','menu.close.others':'关闭其他标签',
 'menu.add.to.new.group':'添加到新组','menu.add.to.group':'添加到分组','menu.remove.from.group':'移出分组',
 'menu.ungroup':'取消分组','menu.expand':'展开','menu.collapse':'折叠','rename.group':'重命名分组',
 'group.color':'分组颜色','group.pill.tooltip':'点击展开或折叠标签组','group.name.label':'名称',
 'group.name.placeholder':'分组名称','group.color.n':'分组颜色 ?','group.default.name':'分组'
}

export function layoutTranslator(english:boolean,registry){
 return (key:string)=>{
  if(key.startsWith('oggi.view.'))return registry[key.slice(10)]?.title||key
  if(!key.startsWith('flexlayout.ui.'))return key
  return (english?I18nLabelDefaults[key]:labels[key.slice(14)])||key
 }
}

export const flowLabels={
 'controls.ariaLabel':'画布控制','controls.zoomIn.ariaLabel':'放大','controls.zoomOut.ariaLabel':'缩小',
 'controls.fitView.ariaLabel':'适应窗口','controls.interactive.ariaLabel':'切换交互模式',
 'minimap.ariaLabel':'缩略图','handle.ariaLabel':'连接点',
 'node.a11yDescription.default':'按回车或空格选择节点，方向键移动，退出键取消。',
 'node.a11yDescription.keyboardDisabled':'按回车或空格选择节点，退出键取消。',
 'edge.a11yDescription.default':'按回车或空格选择连线，退出键取消。',
 'node.a11yDescription.ariaLiveMessage':({x,y})=>'节点已移至（'+x+'，'+y+'）'
}
const states={
 running:['运行中','Running'],completed:['已完成','Completed'],pending:['待执行','Pending'],
 queued:['排队中','Queued'],waiting:['等待中','Waiting'],failed:['失败','Failed'],
 cancelled:['已取消','Cancelled'],blocked:['受阻','Blocked'],skipped:['已跳过','Skipped'],
 ready:['就绪','Ready'],paused:['已暂停','Paused'],planned:['已计划','Planned'],done:['已完成','Done'],
 approved:['已批准','Approved'],active:['进行中','Active'],stopped:['已停止','Stopped']
}
export const statusText=(value,t)=>states[value]?t(...states[value]):value
