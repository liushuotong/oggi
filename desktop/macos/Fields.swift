import SwiftUI

// Give editable controls an explicit hit area and a visible focus ring in both themes.
private struct InputSurface: ViewModifier {
    @FocusState private var editing:Bool
    func body(content:Content) -> some View {
        content.textFieldStyle(.plain).multilineTextAlignment(.leading)
            .focused($editing)
            .padding(.horizontal,10).padding(.vertical,7)
            .frame(maxWidth:.infinity,minHeight:34,alignment:.leading)
            .background(Color.primary.opacity(0.035),in:RoundedRectangle(cornerRadius:7))
            .overlay(RoundedRectangle(cornerRadius:7)
                .strokeBorder(Color.primary.opacity(editing ? 0.75 : 0.26),lineWidth:editing ? 1.5 : 1)
                .allowsHitTesting(false))
            .contentShape(Rectangle())
            .simultaneousGesture(TapGesture().onEnded {editing = true})
    }
}
extension View {
    func inputSurface() -> some View { modifier(InputSurface()) }
}

struct FieldGroup<Content:View>:View {
    let title:String
    @ViewBuilder let content:Content
    var body:some View {
        VStack(alignment:.leading,spacing:6) {
            Text(title).fontWeight(.medium)
            content
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}
