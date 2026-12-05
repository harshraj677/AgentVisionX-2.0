export class ApiError extends Error {
  constructor(
    message: string,
    public code: string,
    public status?: number,
    public requestId?: string,
    public details?: unknown,
  ) {
    super(message);
  }
}
