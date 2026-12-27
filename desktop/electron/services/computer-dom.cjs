/*
 * Adapted from MoonshotAI/kimi-code @ 52368f0, apps/desktop/src/main/browser/
 * browser-element-semantics.ts, browser-text-script.ts and browser-page.ts
 * MIT License
 *
 * Copyright (c) 2026 Moonshot AI
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */
'use strict'

// This fixed function runs in an isolated Chromium world. Only JSON data crosses
// the boundary. A page cannot supply selectors, functions or change the ref map.
module.exports = function browserDOM(command) {
  const SENSITIVE_AUTOCOMPLETE_TOKENS = [
      'current-password',
      'new-password',
      'one-time-code',
      'cc-number',
      'cc-csc'
  ];
  function browserElementSemantics(sensitiveTokens) {
      const isSensitive = (element)=>{
          if (element.matches('iframe,object,embed')) return true
          if (element.matches('input,textarea,select,[contenteditable],[role="textbox"]')) {
              const label = [element.name, element.id, element.placeholder, element.getAttribute('aria-label'),
                  ...Array.from(element.labels || [], x=>x.innerText)].join(' ')
              if (/pass(?:word|phrase|wd)|secret|token|api[ ._-]?key|private[ ._-]?key|verification[ _-]?code|credit.?card|cvv|cvc|\botp\b|密码|密钥|验证码|口令|银行卡/i.test(label)) return true
          }
          const autocomplete = (element.getAttribute('autocomplete') || '').trim().toLowerCase().split(/\s+/);
          if (autocomplete.some((token)=>sensitiveTokens.includes(token))) return true;
          return element.tagName === 'INPUT' && (element.getAttribute('type') || 'text').trim().toLowerCase() === 'password';
      };
      const textOf = (element)=>(element.innerText || element.textContent || '').replace(/\s+/g, ' ').trim();
      const roleOf = (element)=>{
          const explicit = element.getAttribute('role');
          if (explicit) return explicit;
          const tag = element.tagName.toLowerCase();
          if (tag === 'a') return 'link';
          if (tag === 'button' || tag === 'summary') return 'button';
          if (tag === 'select') return 'combobox';
          if (tag === 'textarea') return 'textbox';
          if (/^h[1-6]$/.test(tag)) return 'heading';
          if (tag === 'input') {
              if(element.type==='file')return 'file';
              const type = (element.getAttribute('type') || 'text').toLowerCase();
              if (type === 'checkbox' || type === 'radio') return type;
              if (type === 'button' || type === 'submit' || type === 'reset') return 'button';
              if (type === 'range') return 'slider';
              if (type === 'search') return element.list ? 'combobox' : 'searchbox';
              if (type === 'number') return 'spinbutton';
              return 'textbox';
          }
          return element.isContentEditable ? 'textbox' : 'generic';
      };
      const nameOf = (element)=>{
          const labelledBy = element.getAttribute('aria-labelledby');
          if (labelledBy) {
              const label = labelledBy.split(/\s+/).map((id)=>document.getElementById(id)?.textContent || '').join(' ').replace(/\s+/g, ' ').trim();
              if (label) return label;
          }
          const direct = element.getAttribute('aria-label') || element.getAttribute('alt') || element.getAttribute('title');
          if (direct) return direct.trim();
          const labels = element.labels;
          if (labels?.length) {
              const label = Array.from(labels).map(textOf).join(' ').trim();
              if (label) return label;
          }
          return (element.getAttribute('placeholder') || (isSensitive(element) ? '' : textOf(element))).trim();
      };
      return {
          isSensitive,
          textOf,
          roleOf,
          nameOf
      };
  }

  function collectBrowserText(rootSensitive) {
      const root = document.body;
      const groups = [];
      let scanned = 0;
      let characters = 0;
      let scanTruncated = false;
      const parentOf = (node)=>node.assignedSlot ?? node.parentElement ?? (node.getRootNode().host || null);
      const ownerOf = (node)=>{
          let fallback = null;
          for(let parent = parentOf(node); parent; parent = parentOf(parent)){
              const tag = parent.tagName.toLowerCase();
              if (tag === 'tr') return {
                  element: parent,
                  kind: 'table-row'
              };
              if (tag === 'li') return {
                  element: parent,
                  kind: 'list-item'
              };
              if (/^h[1-6]$/.test(tag)) return {
                  element: parent,
                  kind: 'heading'
              };
              if (!fallback && /^(p|pre|blockquote|div|section|article)$/.test(tag)) fallback = parent;
              if (parent === root) break;
          }
          return {
              element: fallback ?? root,
              kind: 'paragraph'
          };
      };
      const stack = [
          root
      ];
      while(stack.length){
          if (++scanned > 10000 || characters >= 12000) {
              scanTruncated = true;
              break;
          }
          const node = stack.pop();
          if (node.nodeType === 1) {
              const element = node;
              if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|INPUT|TEXTAREA|SELECT)$/.test(element.tagName)) continue;
              if (rootSensitive(element)) continue;
              const style = getComputedStyle(element);
              if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse' || Number(style.opacity) === 0) continue;
              const children = element.tagName === 'SLOT' ? element.assignedNodes({
                  flatten: true
              }) : element.shadowRoot?.childNodes ?? element.childNodes;
              for(let i = children.length - 1; i >= 0; i--)stack.push(children[i]);
          } else if (node.nodeType === 3 && node.nodeValue) {
              const parent = parentOf(node);
              if (!parent) continue;
              const range = document.createRange();
              range.selectNodeContents(node);
              if (range.getClientRects().length === 0) continue;
              const rect = range.getBoundingClientRect();
              if (rect.bottom <= 0 || rect.right <= 0 || rect.top >= innerHeight || rect.left >= innerWidth) continue;
              const owner = ownerOf(node);
              let group = groups.at(-1);
              if (group?.element !== owner.element) {
                  group = {
                      ...owner,
                      pieces: []
                  };
                  groups.push(group);
              }
              const remaining = 12000 - characters;
              const value = node.nodeValue.slice(0, remaining);
              const previous = group.lastRect;
              if (previous && (rect.top >= previous.bottom - 0.5 || rect.left > previous.right + 1)) group.pieces.push(' ');
              group.pieces.push(value);
              group.lastRect = rect;
              characters += value.length;
              if (value.length < node.nodeValue.length) {
                  scanTruncated = true;
                  break;
              }
          }
      }
      return {
          text: groups.map(g => g.pieces.join('').replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n').slice(0, 12000),
          scanTruncated,
      };
  }

  const {isSensitive, roleOf, nameOf} = browserElementSemantics(SENSITIVE_AUTOCOMPLETE_TOKENS)
  const viewport = [location.href,innerWidth,innerHeight,scrollX,scrollY,devicePixelRatio].join('|')
  const parent = node => node.parentElement || node.getRootNode()?.host
  const protectedNode = node => {
    for(let el=node;el;el=parent(el)){
      if(isSensitive(el) || (el.control && el.tagName==='LABEL' && isSensitive(el.control)))return true
    }
    return false
  }
  const fail = message => ({error:message})
  const stale = () => fail('The browser snapshot or target changed. Observe the page again.')
  const visible = el => el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && !el.closest('[inert],[aria-hidden=true]')
  const disabled = el => el.matches(':disabled,[aria-disabled=true]') || !!el.closest('[inert]')
  function active(){
    let el=document.activeElement
    while(el?.shadowRoot?.activeElement)el=el.shadowRoot.activeElement
    return el
  }
  function at({x,y}){
    let hit=document.elementFromPoint(x,y)
    while(hit?.shadowRoot){
      const inner=hit.shadowRoot.elementFromPoint(x,y)
      if(!inner||inner===hit)break
      hit=inner
    }
    return hit
  }
  function reach(el){
    const rect=el.getBoundingClientRect()
    const left=Math.max(0,rect.left),right=Math.min(innerWidth,rect.right)
    const top=Math.max(0,rect.top),bottom=Math.min(innerHeight,rect.bottom)
    if(right<=left||bottom<=top)return null
    for(const [fx,fy] of [[.5,.5],[.5,.15],[.5,.85],[.15,.5],[.85,.5]]){
      const point={x:left+(right-left)*fx,y:top+(bottom-top)*fy}
      const hit=at(point)
      if(!hit||protectedNode(hit))continue
      for(let n=hit;n;n=parent(n))if(n===el)return point
    }
    return null
  }
  function bounds(el){
    const {x,y,width,height}=el.getBoundingClientRect()
    return {x,y,width,height}
  }
  function describe(el){
    const box=bounds(el)
    const name=nameOf(el) || (['button','submit','reset'].includes(el.type)?el.value:'')
    const item={role:roleOf(el).slice(0,48),name:name.slice(0,180),bounds:box}
    if(typeof el.value==='string'&&el.type!=='file')item.value=el.value.slice(0,300)
    if(disabled(el))item.disabled=true
    if(['checkbox','radio'].includes(el.type))item.checked=el.checked
    if(el.hasAttribute('aria-checked'))item.checked=el.getAttribute('aria-checked')==='true'
    if(el.hasAttribute('aria-expanded'))item.expanded=el.getAttribute('aria-expanded')==='true'
    if(el instanceof HTMLSelectElement){
      item.options=Array.from(el.options).slice(0,24).map(o=>({name:o.label.slice(0,80),value:o.value.slice(0,80)}))
      item.optionsTruncated=el.options.length>item.options.length
    }
    const signature=JSON.stringify([item,el.href,el.type,el.name,el.value,el.formAction,el.form?.action,el.readOnly])
    return {item,signature}
  }
  if(!document.body)return fail('Page is not ready. Observe again.')
  if(command.op==='observe'){
    const snapshotId=command.snapshot
    const entries=new Map(),elements=[],masks=[]
    const selector='a[href],button,input,select,textarea,summary,canvas,[role],[contenteditable=true],[contenteditable=""],[tabindex],[onclick],[draggable=true],h1,h2,h3'
    const roots=[document]
    let scanned=0,limited=false,output=0,exhausted=false,focused
    const focus=active()
    while(roots.length&&!exhausted){
      const walker=document.createTreeWalker(roots.pop(),NodeFilter.SHOW_ELEMENT)
      let el
      while((el=walker.nextNode())){
        if(++scanned>10000){exhausted=true;break}
        if(el.shadowRoot)roots.push(el.shadowRoot)
        const sensitive=isSensitive(el)
        if(!sensitive&&!el.matches(selector))continue
        const rect=el.getBoundingClientRect()
        if(!rect.width||!rect.height||rect.bottom<=0||rect.right<=0||rect.top>=innerHeight||rect.left>=innerWidth)continue
        if(sensitive||el.type==='file')masks.push(bounds(el))
        if(sensitive)continue
        if(elements.length>=120||output>24000){limited=true;continue}
        if(!visible(el)||protectedNode(el))continue
        const {item,signature}=describe(el)
        const ref='e'+(elements.length+1)
        entries.set(ref,{el,signature})
        elements.push({ref,...item})
        if(el===focus)focused=ref
        output+=JSON.stringify(item).length
      }
    }
    const previous=globalThis.__oggiSnapshot
    previous?.observer.disconnect()
    const state={snapshotId,entries,viewport,focus,focused,modified:false}
    state.observer=new MutationObserver(()=>{state.modified=true;state.observer.disconnect()})
    state.observer.observe(document,{attributes:true,childList:true,subtree:true,characterData:true})
    globalThis.__oggiSnapshot=state
    const {text,scanTruncated}=collectBrowserText(isSensitive)
    return {snapshot:snapshotId,title:document.title.slice(0,256),elements,text,width:innerWidth,height:innerHeight,
      scrollX,scrollY,focused,masks,exhausted,truncated:exhausted||limited||scanTruncated}
  }

  const state=globalThis.__oggiSnapshot
  if(!state||state.snapshotId!==command.snapshot||state.viewport!==viewport)return stale()
  const {op,ref,text}=command
  if(op==='capture')return state.modified?stale():{ok:true}
  const keyboard=op==='type'||op==='key'||op==='select'
  const entry=state.entries.get(ref|| (keyboard?state.focused:''))
  if(ref&&!entry)return stale()
  let point,el=entry?.el
  if(entry){
    if(!el.isConnected||!visible(el)||protectedNode(el)||entry.signature!==describe(el).signature)return stale()
    if(disabled(el))return fail('The target is disabled.')
    point=reach(el)
    if(!point)return fail('The target is covered or outside the viewport.')
  }else{
    if(keyboard)return fail('Choose a focused, editable control by ref.')
    if(state.modified)return stale()
    point={x:command.x,y:command.y}
    el=at(point)
    if(!el||protectedNode(el)||disabled(el))return fail('Protected or unavailable target.')
  }
  if(op==='drag'&&(!at(command.end)||protectedNode(at(command.end))))return fail('Protected or unavailable drop target.')
  if(op==='upload'){
    if(!entry||!(el instanceof HTMLInputElement)||el.type!=='file'||el.webkitdirectory)
      return fail('Select one visible file input by ref.')
    return el
  }
  if(el.type==='file'||el.closest('label')?.control?.type==='file')return fail('Use upload on the file input.')
  if(el.closest('a[href]')?.protocol==='javascript:')return fail('Unsupported navigation.')
  if(!keyboard)return {point}
  if(!ref&&active()!==state.focus)return stale()
  if(op==='select'){
    if(!(el instanceof HTMLSelectElement))return fail('Choose a native select control.')
    const options=Array.from(el.options)
    const option=options.find(o=>o.value===text)||options.find(o=>o.label===text||o.text===text)
    if(!option||option.disabled||option.closest('optgroup')?.disabled)return fail('No enabled option matched.')
    el.selectedIndex=option.index
    el.dispatchEvent(new Event('input',{bubbles:true,composed:true}))
    el.dispatchEvent(new Event('change',{bubbles:true,composed:true}))
    if(el.isConnected&&el.options[el.selectedIndex]!==option)return fail('Page rejected the selection.')
    return {ok:true}
  }
  if(op==='type'&&!(el.isContentEditable||el instanceof HTMLTextAreaElement||
     (el instanceof HTMLInputElement&&['search','text','email','tel','url','number'].includes(el.type))))
    return fail('Target is not a text field.')
  if(command.guard){
    if(el!==active()||el.readOnly&&op==='type')return stale()
    return {ok:true}
  }
  el.focus({preventScroll:true})
  if(active()!==el||protectedNode(el)||!el.isConnected)return stale()
  if(op==='type'){
    if(el.readOnly)return fail('The target is read-only.')
    if(command.replace){
      if(el.isContentEditable){
        const range=document.createRange()
        range.selectNodeContents(el)
        const selection=window.getSelection()
        selection.removeAllRanges()
        selection.addRange(range)
      }else el.select()
    }else if(el.isContentEditable){
      const selection=window.getSelection()
      selection.selectAllChildren(el)
      selection.collapseToEnd()
    }else if(el.selectionEnd!=null)el.setSelectionRange(el.value.length,el.value.length)
  }
  return {ok:true}
}
