import AsyncStorage from '@react-native-async-storage/async-storage';

import type { Conversation } from '@/types/chat';

const KEY = 'agentvision.conversations.v1';
const MAX_CONVERSATIONS = 50;

let storageKey = KEY;

/** Keeps each signed-in account's history separate on a shared device. Without sign-in the original key is used. */
export function setStorageOwner(userId: string | null): void {
  storageKey = userId ? `${KEY}.${userId}` : KEY;
}

export async function loadConversations(): Promise<Conversation[]> {
  try {
    const raw = await AsyncStorage.getItem(storageKey);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export async function saveConversations(conversations: Conversation[]): Promise<void> {
  try {
    const trimmed = conversations.filter((c) => c.messages.length > 0).slice(0, MAX_CONVERSATIONS);
    await AsyncStorage.setItem(storageKey, JSON.stringify(trimmed));
  } catch {
    // Local history is a convenience; never crash because of it.
  }
}
