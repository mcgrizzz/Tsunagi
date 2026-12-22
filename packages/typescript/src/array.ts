// Array.isArray narrows readonly inputs to any[], losing their element types.
export const isArray: (value: unknown) => value is readonly unknown[] = Array.isArray;
