/** Small typed facade for the pinned, offline React runtime. No external CDN is contacted. */
export interface ElementNode { type: unknown; props: unknown; key: string | null }
export type Node = ElementNode | string | number | boolean | null | undefined | Node[];
export type Setter<T> = (value: T | ((previous: T) => T)) => void;
export interface Ref<T> { current: T }
export interface ChangeEvent<T> { currentTarget: T; target: T }
export interface PointerEvent<T> {
  currentTarget: T; clientX: number; clientY: number; pointerId: number;
  preventDefault(): void; stopPropagation(): void;
}
export interface FormEvent { preventDefault(): void }
interface ReactRuntime {
  createElement(type: unknown, props: unknown, ...children: Node[]): ElementNode;
  Fragment: unknown;
  useState<T>(initial: T | (() => T)): [T, Setter<T>];
  useEffect(effect: () => void | (() => void), deps?: readonly unknown[]): void;
  useMemo<T>(factory: () => T, deps: readonly unknown[]): T;
  useRef<T>(initial: T): Ref<T>;
}
declare global {
  interface Window {
    React: ReactRuntime;
    ReactDOM: { createRoot(container: HTMLElement): { render(node: Node): void } };
  }
  namespace JSX {
    interface Element extends ElementNode {}
    interface ElementChildrenAttribute { children: unknown }
    interface IntrinsicAttributes { key?: string | number }
    interface IntrinsicElements { [element: string]: { [property: string]: unknown; children?: Node } }
  }
}
export const React = window.React;
export const { useState, useEffect, useMemo, useRef } = React;
export default React;
