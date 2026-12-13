/**
 * The Creators list with its `@modal` slot: a click on a card opens the profile there as a
 * drawer (the intercepted `/creators/<id>`); a direct load of `/creators/<id>` is the full page.
 */
export default function Layout({ children, modal }: LayoutProps<"/creators">) {
  return (
    <>
      {children}
      {modal}
    </>
  );
}
