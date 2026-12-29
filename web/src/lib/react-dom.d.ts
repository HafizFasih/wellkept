// The one thing we use from react-dom, whose own types aren't installed.
declare module "react-dom" {
  export function createPortal(node: import("react").ReactNode, to: Element): import("react").ReactPortal;
}
