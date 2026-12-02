export type Json =
  | string
  | number
  | boolean
  | null
  | { [key: string]: Json | undefined }
  | Json[]

export type Database = {
  graphql_public: {
    Tables: {
      [_ in never]: never
    }
    Views: {
      [_ in never]: never
    }
    Functions: {
      graphql: {
        Args: {
          extensions?: Json
          operationName?: string
          query?: string
          variables?: Json
        }
        Returns: Json
      }
    }
    Enums: {
      [_ in never]: never
    }
    CompositeTypes: {
      [_ in never]: never
    }
  }
  public: {
    Tables: {
      agents: {
        Row: {
          allowed_mcp_server_ids: string[]
          allowed_skill_ids: string[]
          created_at: string
          deleted_at: string | null
          icon: string | null
          id: string
          model_id: string | null
          name: string
          pinned: boolean
          slug: string
          system_prompt: string
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          allowed_mcp_server_ids?: string[]
          allowed_skill_ids?: string[]
          created_at?: string
          deleted_at?: string | null
          icon?: string | null
          id: string
          model_id?: string | null
          name: string
          pinned?: boolean
          slug: string
          system_prompt?: string
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          allowed_mcp_server_ids?: string[]
          allowed_skill_ids?: string[]
          created_at?: string
          deleted_at?: string | null
          icon?: string | null
          id?: string
          model_id?: string | null
          name?: string
          pinned?: boolean
          slug?: string
          system_prompt?: string
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: []
      }
      artifacts: {
        Row: {
          content: string | null
          conversation_id: string | null
          created_at: string
          id: string
          kind: string
          language: string | null
          message_id: string | null
          pinned: boolean
          storage_path: string | null
          versions: Json | null
          title: string | null
          user_id: string
          workspace_id: string
        }
        Insert: {
          content?: string | null
          conversation_id?: string | null
          created_at?: string
          id: string
          kind: string
          language?: string | null
          message_id?: string | null
          pinned?: boolean
          storage_path?: string | null
          versions?: Json | null
          title?: string | null
          user_id: string
          workspace_id: string
        }
        Update: {
          content?: string | null
          conversation_id?: string | null
          created_at?: string
          id?: string
          kind?: string
          language?: string | null
          message_id?: string | null
          pinned?: boolean
          storage_path?: string | null
          versions?: Json | null
          title?: string | null
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "artifacts_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "artifacts_message_id_fkey"
            columns: ["message_id"]
            isOneToOne: false
            referencedRelation: "messages"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "artifacts_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      conversation_files: {
        Row: {
          added_at: string
          conversation_id: string
          file_id: string
          id: string
          user_id: string
        }
        Insert: {
          added_at?: string
          conversation_id: string
          file_id: string
          id: string
          user_id: string
        }
        Update: {
          added_at?: string
          conversation_id?: string
          file_id?: string
          id?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "conversation_files_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "conversation_files_file_id_fkey"
            columns: ["file_id"]
            isOneToOne: false
            referencedRelation: "files"
            referencedColumns: ["id"]
          },
        ]
      }
      conversation_mcp_resources: {
        Row: {
          added_at: string
          conversation_id: string
          id: string
          resource_id: string
          user_id: string
        }
        Insert: {
          added_at?: string
          conversation_id: string
          id: string
          resource_id: string
          user_id: string
        }
        Update: {
          added_at?: string
          conversation_id?: string
          id?: string
          resource_id?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "conversation_mcp_resources_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "conversation_mcp_resources_resource_id_fkey"
            columns: ["resource_id"]
            isOneToOne: false
            referencedRelation: "mcp_resources"
            referencedColumns: ["id"]
          },
        ]
      }
      conversation_url_bookmarks: {
        Row: {
          added_at: string
          bookmark_id: string
          conversation_id: string
          id: string
          user_id: string
        }
        Insert: {
          added_at?: string
          bookmark_id: string
          conversation_id: string
          id: string
          user_id: string
        }
        Update: {
          added_at?: string
          bookmark_id?: string
          conversation_id?: string
          id?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "conversation_url_bookmarks_bookmark_id_fkey"
            columns: ["bookmark_id"]
            isOneToOne: false
            referencedRelation: "url_bookmarks"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "conversation_url_bookmarks_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
        ]
      }
      conversations: {
        Row: {
          created_at: string
          file_retrieval_modes: Json
          forked_from_message_id: string | null
          id: string
          parent_id: string | null
          pinned: boolean
          saved_item_ids: string[]
          selected_file_ids: string[]
          selected_mcp_resource_ids: string[]
          selected_saved_item_ids: string[]
          selected_url_bookmark_ids: string[]
          skill_prefs: Json
          system_prompt: string
          title: string
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          created_at?: string
          file_retrieval_modes?: Json
          forked_from_message_id?: string | null
          id: string
          parent_id?: string | null
          pinned?: boolean
          saved_item_ids?: string[]
          selected_file_ids?: string[]
          selected_mcp_resource_ids?: string[]
          selected_saved_item_ids?: string[]
          selected_url_bookmark_ids?: string[]
          skill_prefs?: Json
          system_prompt?: string
          title: string
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          created_at?: string
          file_retrieval_modes?: Json
          forked_from_message_id?: string | null
          id?: string
          parent_id?: string | null
          pinned?: boolean
          saved_item_ids?: string[]
          selected_file_ids?: string[]
          selected_mcp_resource_ids?: string[]
          selected_saved_item_ids?: string[]
          selected_url_bookmark_ids?: string[]
          skill_prefs?: Json
          system_prompt?: string
          title?: string
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "conversations_forked_from_message_id_fkey"
            columns: ["forked_from_message_id"]
            isOneToOne: false
            referencedRelation: "messages"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "conversations_parent_id_fkey"
            columns: ["parent_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "conversations_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      documents: {
        Row: {
          content: string
          created_at: string
          id: string
          position: number | null
          title: string
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          content?: string
          created_at?: string
          id: string
          position?: number | null
          title: string
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          content?: string
          created_at?: string
          id?: string
          position?: number | null
          title?: string
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "documents_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      files: {
        Row: {
          deleted_at: string | null
          external_url: string | null
          extracted_kind: string | null
          extracted_text: string | null
          extraction_status: string | null
          extraction_truncated: boolean
          full_text: string | null
          full_text_tsv: unknown
          id: string
          image_data_url: string | null
          key_topics: string[]
          name: string
          size: number
          storage_path: string | null
          summary: string | null
          type: string
          uploaded_at: string
          user_id: string
        }
        Insert: {
          deleted_at?: string | null
          external_url?: string | null
          extracted_kind?: string | null
          extracted_text?: string | null
          extraction_status?: string | null
          extraction_truncated?: boolean
          full_text?: string | null
          full_text_tsv?: unknown
          id: string
          image_data_url?: string | null
          key_topics?: string[]
          name: string
          size: number
          storage_path?: string | null
          summary?: string | null
          type: string
          uploaded_at?: string
          user_id: string
        }
        Update: {
          deleted_at?: string | null
          external_url?: string | null
          extracted_kind?: string | null
          extracted_text?: string | null
          extraction_status?: string | null
          extraction_truncated?: boolean
          full_text?: string | null
          full_text_tsv?: unknown
          id?: string
          image_data_url?: string | null
          key_topics?: string[]
          name?: string
          size?: number
          storage_path?: string | null
          summary?: string | null
          type?: string
          uploaded_at?: string
          user_id?: string
        }
        Relationships: []
      }
      file_sections: {
        Row: {
          content: string
          created_at: string
          embedding: string | null
          file_id: string
          id: string
          section_index: number
          user_id: string
        }
        Insert: {
          content: string
          created_at?: string
          embedding?: string | null
          file_id: string
          id?: string
          section_index: number
          user_id: string
        }
        Update: {
          content?: string
          created_at?: string
          embedding?: string | null
          file_id?: string
          id?: string
          section_index?: number
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "file_sections_file_id_fkey"
            columns: ["file_id"]
            isOneToOne: false
            referencedRelation: "files"
            referencedColumns: ["id"]
          },
        ]
      }
      mcp_resource_bindings: {
        Row: {
          added_at: string
          id: string
          resource_id: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          added_at?: string
          id: string
          resource_id: string
          user_id: string
          workspace_id: string
        }
        Update: {
          added_at?: string
          id?: string
          resource_id?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "mcp_resource_bindings_resource_id_fkey"
            columns: ["resource_id"]
            isOneToOne: false
            referencedRelation: "mcp_resources"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "mcp_resource_bindings_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      mcp_resources: {
        Row: {
          added_at: string
          deleted_at: string | null
          description: string | null
          id: string
          mime_type: string | null
          name: string
          server_id: string
          uri: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          added_at?: string
          deleted_at?: string | null
          description?: string | null
          id: string
          mime_type?: string | null
          name: string
          server_id: string
          uri: string
          user_id: string
          workspace_id: string
        }
        Update: {
          added_at?: string
          deleted_at?: string | null
          description?: string | null
          id?: string
          mime_type?: string | null
          name?: string
          server_id?: string
          uri?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "mcp_resources_server_id_fkey"
            columns: ["server_id"]
            isOneToOne: false
            referencedRelation: "mcp_servers"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "mcp_resources_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      mcp_servers: {
        Row: {
          capabilities: Json | null
          capabilities_fetched_at: string | null
          created_at: string
          credential_fingerprint: string | null
          credential_mode: string
          credentials_encrypted: string | null
          deleted_at: string | null
          enabled: boolean
          id: string
          name: string
          requires_approval: boolean
          transport: string
          updated_at: string
          url: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          capabilities?: Json | null
          capabilities_fetched_at?: string | null
          created_at?: string
          credential_fingerprint?: string | null
          credential_mode: string
          credentials_encrypted?: string | null
          deleted_at?: string | null
          enabled?: boolean
          id: string
          name: string
          requires_approval?: boolean
          transport: string
          updated_at?: string
          url: string
          user_id: string
          workspace_id: string
        }
        Update: {
          capabilities?: Json | null
          capabilities_fetched_at?: string | null
          created_at?: string
          credential_fingerprint?: string | null
          credential_mode?: string
          credentials_encrypted?: string | null
          deleted_at?: string | null
          enabled?: boolean
          id?: string
          name?: string
          requires_approval?: boolean
          transport?: string
          updated_at?: string
          url?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "mcp_servers_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      messages: {
        Row: {
          attached_file_ids: string[]
          compressed: boolean
          content: string
          conversation_id: string
          created_at: string
          error: Json | null
          generated_files: Json | null
          generated_images: Json | null
          id: string
          kind: string | null
          position: number
          reasoning: string | null
          reasoning_duration_ms: number | null
          recap_message_ids: string[]
          role: string
          suggestions: string[]
          tool_calls: Json | null
          turn_persona: Json | null
          user_id: string
        }
        Insert: {
          attached_file_ids?: string[]
          compressed?: boolean
          content: string
          conversation_id: string
          created_at?: string
          error?: Json | null
          generated_files?: Json | null
          generated_images?: Json | null
          id: string
          kind?: string | null
          position: number
          reasoning?: string | null
          reasoning_duration_ms?: number | null
          recap_message_ids?: string[]
          role: string
          suggestions?: string[]
          tool_calls?: Json | null
          turn_persona?: Json | null
          user_id: string
        }
        Update: {
          attached_file_ids?: string[]
          compressed?: boolean
          content?: string
          conversation_id?: string
          created_at?: string
          error?: Json | null
          generated_files?: Json | null
          generated_images?: Json | null
          id?: string
          kind?: string | null
          position?: number
          reasoning?: string | null
          reasoning_duration_ms?: number | null
          recap_message_ids?: string[]
          role?: string
          suggestions?: string[]
          tool_calls?: Json | null
          turn_persona?: Json | null
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "messages_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
        ]
      }
      notes: {
        Row: {
          body: string
          conversation_id: string | null
          created_at: string
          id: string
          kind: string
          message_id: string | null
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          body: string
          conversation_id?: string | null
          created_at?: string
          id: string
          kind?: string
          message_id?: string | null
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          body?: string
          conversation_id?: string | null
          created_at?: string
          id?: string
          kind?: string
          message_id?: string | null
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "notes_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "notes_message_id_fkey"
            columns: ["message_id"]
            isOneToOne: false
            referencedRelation: "messages"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "notes_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      profiles: {
        Row: {
          created_at: string
          custom_instructions_about: string
          custom_instructions_style: string
          email: string | null
          id: string
          memory_enabled: boolean
        }
        Insert: {
          created_at?: string
          custom_instructions_about?: string
          custom_instructions_style?: string
          email?: string | null
          id: string
          memory_enabled?: boolean
        }
        Update: {
          created_at?: string
          custom_instructions_about?: string
          custom_instructions_style?: string
          email?: string | null
          id?: string
          memory_enabled?: boolean
        }
        Relationships: []
      }
      prompts: {
        Row: {
          created_at: string
          deleted_at: string | null
          id: string
          name: string
          slug: string
          template: string
          updated_at: string
          user_id: string
          variables: string[]
          workspace_id: string
        }
        Insert: {
          created_at?: string
          deleted_at?: string | null
          id: string
          name: string
          slug: string
          template: string
          updated_at?: string
          user_id: string
          variables?: string[]
          workspace_id: string
        }
        Update: {
          created_at?: string
          deleted_at?: string | null
          id?: string
          name?: string
          slug?: string
          template?: string
          updated_at?: string
          user_id?: string
          variables?: string[]
          workspace_id?: string
        }
        Relationships: []
      }
      resources: {
        Row: {
          added_at: string
          file_id: string
          id: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          added_at?: string
          file_id: string
          id: string
          user_id: string
          workspace_id: string
        }
        Update: {
          added_at?: string
          file_id?: string
          id?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "resources_file_id_fkey"
            columns: ["file_id"]
            isOneToOne: false
            referencedRelation: "files"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "resources_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      shares: {
        Row: {
          conversation_id: string | null
          created_at: string
          document_id: string | null
          kind: string
          revoked_at: string | null
          token: string
          user_id: string
        }
        Insert: {
          conversation_id?: string | null
          created_at?: string
          document_id?: string | null
          kind: string
          revoked_at?: string | null
          token: string
          user_id: string
        }
        Update: {
          conversation_id?: string | null
          created_at?: string
          document_id?: string | null
          kind?: string
          revoked_at?: string | null
          token?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "shares_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "shares_document_id_fkey"
            columns: ["document_id"]
            isOneToOne: false
            referencedRelation: "documents"
            referencedColumns: ["id"]
          },
        ]
      }
      run_events: {
        Row: {
          created_at: string
          id: number
          kind: string
          payload: Json
          run_id: string
          seq: number
          step: number
          user_id: string
        }
        Insert: {
          created_at?: string
          id?: number
          kind: string
          payload: Json
          run_id: string
          seq: number
          step: number
          user_id: string
        }
        Update: {
          created_at?: string
          id?: number
          kind?: string
          payload?: Json
          run_id?: string
          seq?: number
          step?: number
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "run_events_run_id_fkey"
            columns: ["run_id"]
            isOneToOne: false
            referencedRelation: "runs"
            referencedColumns: ["id"]
          },
        ]
      }
      run_jobs: {
        Row: {
          action: string
          attempts: number
          created_at: string
          error: Json | null
          finished_at: string | null
          id: string
          lease_expires_at: string | null
          max_attempts: number
          payload: Json
          run_id: string
          scheduled_at: string
          started_at: string | null
          status: string
          updated_at: string
          user_id: string
        }
        Insert: {
          action: string
          attempts?: number
          created_at?: string
          error?: Json | null
          finished_at?: string | null
          id?: string
          lease_expires_at?: string | null
          max_attempts?: number
          payload?: Json
          run_id: string
          scheduled_at?: string
          started_at?: string | null
          status?: string
          updated_at?: string
          user_id: string
        }
        Update: {
          action?: string
          attempts?: number
          created_at?: string
          error?: Json | null
          finished_at?: string | null
          id?: string
          lease_expires_at?: string | null
          max_attempts?: number
          payload?: Json
          run_id?: string
          scheduled_at?: string
          started_at?: string | null
          status?: string
          updated_at?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "run_jobs_run_id_fkey"
            columns: ["run_id"]
            isOneToOne: false
            referencedRelation: "runs"
            referencedColumns: ["id"]
          },
        ]
      }
      task_schedules: {
        Row: {
          created_at: string
          cron: string
          enabled: boolean
          id: string
          last_run_at: string | null
          last_run_task_id: string | null
          max_steps: number | null
          model: string | null
          name: string
          next_run_at: string
          prompt: string
          skills: Json | null
          system_prompt: string | null
          timezone: string
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          created_at?: string
          cron: string
          enabled?: boolean
          id?: string
          last_run_at?: string | null
          last_run_task_id?: string | null
          max_steps?: number | null
          model?: string | null
          name: string
          next_run_at: string
          prompt: string
          skills?: Json | null
          system_prompt?: string | null
          timezone?: string
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          created_at?: string
          cron?: string
          enabled?: boolean
          id?: string
          last_run_at?: string | null
          last_run_task_id?: string | null
          max_steps?: number | null
          model?: string | null
          name?: string
          next_run_at?: string
          prompt?: string
          skills?: Json | null
          system_prompt?: string | null
          timezone?: string
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "task_schedules_last_run_task_id_fkey"
            columns: ["last_run_task_id"]
            isOneToOne: false
            referencedRelation: "runs"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "task_schedules_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      runs: {
        Row: {
          answered_question_ids: string[] | null
          answers_applied_at: string | null
          awaiting_children: boolean | null
          checkpoint: Json | null
          conversation_id: string | null
          created_at: string
          finished_at: string | null
          goal: string | null
          id: string
          lease_expires_at: string | null
          max_steps: number
          metadata: Json
          mode: string
          outcome: Json | null
          parent_run_id: string | null
          pending_children: number
          previous_run_id: string | null
          research: boolean
          result_delivered_at: string | null
          result_message_id: string | null
          root_run_id: string | null
          started_at: string | null
          status: string
          step: number
          thread_id: string
          updated_at: string
          user_id: string
        }
        Insert: {
          answered_question_ids?: string[] | null
          answers_applied_at?: string | null
          awaiting_children?: never
          checkpoint?: Json | null
          conversation_id?: string | null
          created_at?: string
          finished_at?: string | null
          goal?: string | null
          id: string
          lease_expires_at?: string | null
          max_steps?: number
          metadata?: Json
          mode?: string
          outcome?: Json | null
          parent_run_id?: string | null
          pending_children?: number
          previous_run_id?: string | null
          research?: boolean
          result_delivered_at?: string | null
          result_message_id?: string | null
          root_run_id?: string | null
          started_at?: string | null
          status: string
          step?: number
          thread_id: string
          updated_at?: string
          user_id: string
        }
        Update: {
          answered_question_ids?: string[] | null
          answers_applied_at?: string | null
          awaiting_children?: never
          checkpoint?: Json | null
          conversation_id?: string | null
          created_at?: string
          finished_at?: string | null
          goal?: string | null
          id?: string
          lease_expires_at?: string | null
          max_steps?: number
          metadata?: Json
          mode?: string
          outcome?: Json | null
          parent_run_id?: string | null
          pending_children?: number
          previous_run_id?: string | null
          research?: boolean
          result_delivered_at?: string | null
          result_message_id?: string | null
          root_run_id?: string | null
          started_at?: string | null
          status?: string
          step?: number
          thread_id?: string
          updated_at?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "runs_conversation_id_fkey"
            columns: ["conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "runs_parent_run_id_fkey"
            columns: ["parent_run_id"]
            isOneToOne: false
            referencedRelation: "runs"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "runs_previous_run_id_fkey"
            columns: ["previous_run_id"]
            isOneToOne: false
            referencedRelation: "runs"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "runs_result_message_id_fkey"
            columns: ["result_message_id"]
            isOneToOne: false
            referencedRelation: "messages"
            referencedColumns: ["id"]
          },
        ]
      }
      url_bookmarks: {
        Row: {
          content: string
          content_hash: string
          content_truncated: boolean
          created_at: string
          deleted_at: string | null
          description: string | null
          favicon_url: string | null
          fetched_at: string
          id: string
          title: string
          updated_at: string
          url: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          content?: string
          content_hash: string
          content_truncated?: boolean
          created_at?: string
          deleted_at?: string | null
          description?: string | null
          favicon_url?: string | null
          fetched_at?: string
          id: string
          title: string
          updated_at?: string
          url: string
          user_id: string
          workspace_id: string
        }
        Update: {
          content?: string
          content_hash?: string
          content_truncated?: boolean
          created_at?: string
          deleted_at?: string | null
          description?: string | null
          favicon_url?: string | null
          fetched_at?: string
          id?: string
          title?: string
          updated_at?: string
          url?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "url_bookmarks_workspace_id_fkey"
            columns: ["workspace_id"]
            isOneToOne: false
            referencedRelation: "workspaces"
            referencedColumns: ["id"]
          },
        ]
      }
      user_memories: {
        Row: {
          category: string | null
          created_at: string
          fact: string
          id: string
          source_conversation_id: string | null
          source_message_id: string | null
          status: string
          updated_at: string
          user_id: string
        }
        Insert: {
          category?: string | null
          created_at?: string
          fact: string
          id?: string
          source_conversation_id?: string | null
          source_message_id?: string | null
          status?: string
          updated_at?: string
          user_id: string
        }
        Update: {
          category?: string | null
          created_at?: string
          fact?: string
          id?: string
          source_conversation_id?: string | null
          source_message_id?: string | null
          status?: string
          updated_at?: string
          user_id?: string
        }
        Relationships: [
          {
            foreignKeyName: "user_memories_source_conversation_id_fkey"
            columns: ["source_conversation_id"]
            isOneToOne: false
            referencedRelation: "conversations"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "user_memories_source_message_id_fkey"
            columns: ["source_message_id"]
            isOneToOne: false
            referencedRelation: "messages"
            referencedColumns: ["id"]
          },
        ]
      }
      workspaces: {
        Row: {
          canvas_state: Json | null
          created_at: string
          default_model: string | null
          goal: string | null
          id: string
          is_project: boolean
          milestones: Json | null
          name: string
          position: number | null
          skill_prefs: Json
          system_prompt: string | null
          updated_at: string
          user_id: string
        }
        Insert: {
          canvas_state?: Json | null
          created_at?: string
          default_model?: string | null
          goal?: string | null
          id: string
          is_project?: boolean
          milestones?: Json | null
          name: string
          position?: number | null
          skill_prefs?: Json
          system_prompt?: string | null
          updated_at?: string
          user_id: string
        }
        Update: {
          canvas_state?: Json | null
          created_at?: string
          default_model?: string | null
          goal?: string | null
          id?: string
          is_project?: boolean
          milestones?: Json | null
          name?: string
          position?: number | null
          skill_prefs?: Json
          system_prompt?: string | null
          updated_at?: string
          user_id?: string
        }
        Relationships: []
      }
      project_tasks: {
        Row: {
          artifact_id: string | null
          created_at: string
          id: string
          position: number
          status: string
          task_id: string | null
          title: string
          updated_at: string
          user_id: string
          workspace_id: string
        }
        Insert: {
          artifact_id?: string | null
          created_at?: string
          id: string
          position: number
          status: string
          task_id?: string | null
          title: string
          updated_at?: string
          user_id: string
          workspace_id: string
        }
        Update: {
          artifact_id?: string | null
          created_at?: string
          id?: string
          position?: number
          status?: string
          task_id?: string | null
          title?: string
          updated_at?: string
          user_id?: string
          workspace_id?: string
        }
        Relationships: []
      }
    }
    Views: {
      [_ in never]: never
    }
    Functions: {
      cancel_task: {
        Args: {
          p_task_id: string
        }
        Returns: undefined
      }
      create_run: {
        Args: {
          p_checkpoint?: Json
          p_goal?: string
          p_id: string
          p_lease_seconds?: number
          p_max_steps?: number
          p_mode: string
          p_previous_run_id?: string
          p_thread_id: string
        }
        Returns: {
          created: boolean
          id: string
          status: string
        }[]
      }
      create_scheduled_task: {
        Args: {
          p_checkpoint: Json
          p_conversation_id: string
          p_goal: string
          p_id: string
          p_max_steps: number
          p_user_id: string
        }
        Returns: string
      }
      create_task_run: {
        Args: {
          p_checkpoint: Json
          p_conversation_id: string
          p_goal: string
          p_id: string
          p_max_steps: number
        }
        Returns: undefined
      }
      enqueue_run_job: {
        Args: {
          p_action: string
          p_payload?: Json
          p_scheduled_at?: string
          p_task_id: string
        }
        Returns: string
      }
      mark_task_delivered: {
        Args: {
          p_task_id: string
        }
        Returns: string
      }
      match_file_sections: {
        Args: {
          p_file_id: string
          p_query_embedding: string
          p_match_count?: number
        }
        Returns: {
          content: string
          similarity: number
        }[]
      }
      mcp_get_decrypted_credentials: {
        Args: { p_key: string; p_server_id: string }
        Returns: Json
      }
      mcp_upsert_server_with_credentials: {
        Args: {
          p_capabilities?: Json
          p_credentials: Json
          p_enabled?: boolean
          p_id: string
          p_key: string
          p_name: string
          p_requires_approval?: boolean
          p_url: string
          p_workspace_id: string
        }
        Returns: undefined
      }
      search_file_sections: {
        Args: {
          p_file_id: string
          p_query: string
          p_max_fragments?: number
          p_max_words?: number
          p_min_words?: number
        }
        Returns: {
          excerpt: string
          rank: number
        }[]
      }
      task_current_run_id: {
        Args: {
          t: Database["public"]["Tables"]["runs"]["Row"]
        }
        Returns: string
      }
      task_current_run_id_by: {
        Args: {
          p_id: string
          p_parent_task_id: string
          p_root_run_id: string
          p_user_id: string
        }
        Returns: string
      }
      task_run_is_current: {
        Args: {
          t: Database["public"]["Tables"]["runs"]["Row"]
        }
        Returns: boolean
      }
      task_run_is_current_by: {
        Args: {
          p_answers_applied_at: string
          p_id: string
          p_previous_run_id: string
          p_status: string
          p_user_id: string
        }
        Returns: boolean
      }
      task_worker_active_within: {
        Args: {
          p_seconds: number
        }
        Returns: boolean
      }
    }
    Enums: {
      [_ in never]: never
    }
    CompositeTypes: {
      [_ in never]: never
    }
  }
  storage: {
    Tables: {
      buckets: {
        Row: {
          allowed_mime_types: string[] | null
          avif_autodetection: boolean | null
          created_at: string | null
          file_size_limit: number | null
          id: string
          name: string
          owner: string | null
          owner_id: string | null
          public: boolean | null
          type: Database["storage"]["Enums"]["buckettype"]
          updated_at: string | null
        }
        Insert: {
          allowed_mime_types?: string[] | null
          avif_autodetection?: boolean | null
          created_at?: string | null
          file_size_limit?: number | null
          id: string
          name: string
          owner?: string | null
          owner_id?: string | null
          public?: boolean | null
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string | null
        }
        Update: {
          allowed_mime_types?: string[] | null
          avif_autodetection?: boolean | null
          created_at?: string | null
          file_size_limit?: number | null
          id?: string
          name?: string
          owner?: string | null
          owner_id?: string | null
          public?: boolean | null
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string | null
        }
        Relationships: []
      }
      buckets_analytics: {
        Row: {
          created_at: string
          deleted_at: string | null
          format: string
          id: string
          name: string
          type: Database["storage"]["Enums"]["buckettype"]
          updated_at: string
        }
        Insert: {
          created_at?: string
          deleted_at?: string | null
          format?: string
          id?: string
          name: string
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string
        }
        Update: {
          created_at?: string
          deleted_at?: string | null
          format?: string
          id?: string
          name?: string
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string
        }
        Relationships: []
      }
      buckets_vectors: {
        Row: {
          created_at: string
          id: string
          type: Database["storage"]["Enums"]["buckettype"]
          updated_at: string
        }
        Insert: {
          created_at?: string
          id: string
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string
        }
        Update: {
          created_at?: string
          id?: string
          type?: Database["storage"]["Enums"]["buckettype"]
          updated_at?: string
        }
        Relationships: []
      }
      iceberg_namespaces: {
        Row: {
          bucket_name: string
          catalog_id: string
          created_at: string
          id: string
          metadata: Json
          name: string
          updated_at: string
        }
        Insert: {
          bucket_name: string
          catalog_id: string
          created_at?: string
          id?: string
          metadata?: Json
          name: string
          updated_at?: string
        }
        Update: {
          bucket_name?: string
          catalog_id?: string
          created_at?: string
          id?: string
          metadata?: Json
          name?: string
          updated_at?: string
        }
        Relationships: [
          {
            foreignKeyName: "iceberg_namespaces_catalog_id_fkey"
            columns: ["catalog_id"]
            isOneToOne: false
            referencedRelation: "buckets_analytics"
            referencedColumns: ["id"]
          },
        ]
      }
      iceberg_tables: {
        Row: {
          bucket_name: string
          catalog_id: string
          created_at: string
          id: string
          location: string
          name: string
          namespace_id: string
          remote_table_id: string | null
          shard_id: string | null
          shard_key: string | null
          updated_at: string
        }
        Insert: {
          bucket_name: string
          catalog_id: string
          created_at?: string
          id?: string
          location: string
          name: string
          namespace_id: string
          remote_table_id?: string | null
          shard_id?: string | null
          shard_key?: string | null
          updated_at?: string
        }
        Update: {
          bucket_name?: string
          catalog_id?: string
          created_at?: string
          id?: string
          location?: string
          name?: string
          namespace_id?: string
          remote_table_id?: string | null
          shard_id?: string | null
          shard_key?: string | null
          updated_at?: string
        }
        Relationships: [
          {
            foreignKeyName: "iceberg_tables_catalog_id_fkey"
            columns: ["catalog_id"]
            isOneToOne: false
            referencedRelation: "buckets_analytics"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "iceberg_tables_namespace_id_fkey"
            columns: ["namespace_id"]
            isOneToOne: false
            referencedRelation: "iceberg_namespaces"
            referencedColumns: ["id"]
          },
        ]
      }
      migrations: {
        Row: {
          executed_at: string | null
          hash: string
          id: number
          name: string
        }
        Insert: {
          executed_at?: string | null
          hash: string
          id: number
          name: string
        }
        Update: {
          executed_at?: string | null
          hash?: string
          id?: number
          name?: string
        }
        Relationships: []
      }
      objects: {
        Row: {
          bucket_id: string | null
          created_at: string | null
          id: string
          last_accessed_at: string | null
          metadata: Json | null
          name: string | null
          owner: string | null
          owner_id: string | null
          path_tokens: string[] | null
          updated_at: string | null
          user_metadata: Json | null
          version: string | null
        }
        Insert: {
          bucket_id?: string | null
          created_at?: string | null
          id?: string
          last_accessed_at?: string | null
          metadata?: Json | null
          name?: string | null
          owner?: string | null
          owner_id?: string | null
          path_tokens?: string[] | null
          updated_at?: string | null
          user_metadata?: Json | null
          version?: string | null
        }
        Update: {
          bucket_id?: string | null
          created_at?: string | null
          id?: string
          last_accessed_at?: string | null
          metadata?: Json | null
          name?: string | null
          owner?: string | null
          owner_id?: string | null
          path_tokens?: string[] | null
          updated_at?: string | null
          user_metadata?: Json | null
          version?: string | null
        }
        Relationships: [
          {
            foreignKeyName: "objects_bucketId_fkey"
            columns: ["bucket_id"]
            isOneToOne: false
            referencedRelation: "buckets"
            referencedColumns: ["id"]
          },
        ]
      }
      s3_multipart_uploads: {
        Row: {
          bucket_id: string
          created_at: string
          id: string
          in_progress_size: number
          key: string
          metadata: Json | null
          owner_id: string | null
          upload_signature: string
          user_metadata: Json | null
          version: string
        }
        Insert: {
          bucket_id: string
          created_at?: string
          id: string
          in_progress_size?: number
          key: string
          metadata?: Json | null
          owner_id?: string | null
          upload_signature: string
          user_metadata?: Json | null
          version: string
        }
        Update: {
          bucket_id?: string
          created_at?: string
          id?: string
          in_progress_size?: number
          key?: string
          metadata?: Json | null
          owner_id?: string | null
          upload_signature?: string
          user_metadata?: Json | null
          version?: string
        }
        Relationships: [
          {
            foreignKeyName: "s3_multipart_uploads_bucket_id_fkey"
            columns: ["bucket_id"]
            isOneToOne: false
            referencedRelation: "buckets"
            referencedColumns: ["id"]
          },
        ]
      }
      s3_multipart_uploads_parts: {
        Row: {
          bucket_id: string
          created_at: string
          etag: string
          id: string
          key: string
          owner_id: string | null
          part_number: number
          size: number
          upload_id: string
          version: string
        }
        Insert: {
          bucket_id: string
          created_at?: string
          etag: string
          id?: string
          key: string
          owner_id?: string | null
          part_number: number
          size?: number
          upload_id: string
          version: string
        }
        Update: {
          bucket_id?: string
          created_at?: string
          etag?: string
          id?: string
          key?: string
          owner_id?: string | null
          part_number?: number
          size?: number
          upload_id?: string
          version?: string
        }
        Relationships: [
          {
            foreignKeyName: "s3_multipart_uploads_parts_bucket_id_fkey"
            columns: ["bucket_id"]
            isOneToOne: false
            referencedRelation: "buckets"
            referencedColumns: ["id"]
          },
          {
            foreignKeyName: "s3_multipart_uploads_parts_upload_id_fkey"
            columns: ["upload_id"]
            isOneToOne: false
            referencedRelation: "s3_multipart_uploads"
            referencedColumns: ["id"]
          },
        ]
      }
      vector_indexes: {
        Row: {
          bucket_id: string
          created_at: string
          data_type: string
          dimension: number
          distance_metric: string
          id: string
          metadata_configuration: Json | null
          name: string
          updated_at: string
        }
        Insert: {
          bucket_id: string
          created_at?: string
          data_type: string
          dimension: number
          distance_metric: string
          id?: string
          metadata_configuration?: Json | null
          name: string
          updated_at?: string
        }
        Update: {
          bucket_id?: string
          created_at?: string
          data_type?: string
          dimension?: number
          distance_metric?: string
          id?: string
          metadata_configuration?: Json | null
          name?: string
          updated_at?: string
        }
        Relationships: [
          {
            foreignKeyName: "vector_indexes_bucket_id_fkey"
            columns: ["bucket_id"]
            isOneToOne: false
            referencedRelation: "buckets_vectors"
            referencedColumns: ["id"]
          },
        ]
      }
    }
    Views: {
      [_ in never]: never
    }
    Functions: {
      allow_any_operation: {
        Args: { expected_operations: string[] }
        Returns: boolean
      }
      allow_only_operation: {
        Args: { expected_operation: string }
        Returns: boolean
      }
      can_insert_object: {
        Args: { bucketid: string; metadata: Json; name: string; owner: string }
        Returns: undefined
      }
      extension: { Args: { name: string }; Returns: string }
      filename: { Args: { name: string }; Returns: string }
      foldername: { Args: { name: string }; Returns: string[] }
      get_common_prefix: {
        Args: { p_delimiter: string; p_key: string; p_prefix: string }
        Returns: string
      }
      get_size_by_bucket: {
        Args: never
        Returns: {
          bucket_id: string
          size: number
        }[]
      }
      list_multipart_uploads_with_delimiter: {
        Args: {
          bucket_id: string
          delimiter_param: string
          max_keys?: number
          next_key_token?: string
          next_upload_token?: string
          prefix_param: string
        }
        Returns: {
          created_at: string
          id: string
          key: string
        }[]
      }
      list_objects_with_delimiter: {
        Args: {
          _bucket_id: string
          delimiter_param: string
          max_keys?: number
          next_token?: string
          prefix_param: string
          sort_order?: string
          start_after?: string
        }
        Returns: {
          created_at: string
          id: string
          last_accessed_at: string
          metadata: Json
          name: string
          updated_at: string
        }[]
      }
      operation: { Args: never; Returns: string }
      search: {
        Args: {
          bucketname: string
          levels?: number
          limits?: number
          offsets?: number
          prefix: string
          search?: string
          sortcolumn?: string
          sortorder?: string
        }
        Returns: {
          created_at: string
          id: string
          last_accessed_at: string
          metadata: Json
          name: string
          updated_at: string
        }[]
      }
      search_by_timestamp: {
        Args: {
          p_bucket_id: string
          p_level: number
          p_limit: number
          p_prefix: string
          p_sort_column: string
          p_sort_column_after: string
          p_sort_order: string
          p_start_after: string
        }
        Returns: {
          created_at: string
          id: string
          key: string
          last_accessed_at: string
          metadata: Json
          name: string
          updated_at: string
        }[]
      }
      search_v2: {
        Args: {
          bucket_name: string
          levels?: number
          limits?: number
          prefix: string
          sort_column?: string
          sort_column_after?: string
          sort_order?: string
          start_after?: string
        }
        Returns: {
          created_at: string
          id: string
          key: string
          last_accessed_at: string
          metadata: Json
          name: string
          updated_at: string
        }[]
      }
    }
    Enums: {
      buckettype: "STANDARD" | "ANALYTICS" | "VECTOR"
    }
    CompositeTypes: {
      [_ in never]: never
    }
  }
}

type DatabaseWithoutInternals = Omit<Database, "__InternalSupabase">

type DefaultSchema = DatabaseWithoutInternals[Extract<keyof Database, "public">]

export type Tables<
  DefaultSchemaTableNameOrOptions extends
    | keyof (DefaultSchema["Tables"] & DefaultSchema["Views"])
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof (DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"] &
        DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Views"])
    : never = never,
> = DefaultSchemaTableNameOrOptions extends {
  schema: keyof DatabaseWithoutInternals
}
  ? (DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"] &
      DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Views"])[TableName] extends {
      Row: infer R
    }
    ? R
    : never
  : DefaultSchemaTableNameOrOptions extends keyof (DefaultSchema["Tables"] &
        DefaultSchema["Views"])
    ? (DefaultSchema["Tables"] &
        DefaultSchema["Views"])[DefaultSchemaTableNameOrOptions] extends {
        Row: infer R
      }
      ? R
      : never
    : never

export type TablesInsert<
  DefaultSchemaTableNameOrOptions extends
    | keyof DefaultSchema["Tables"]
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"]
    : never = never,
> = DefaultSchemaTableNameOrOptions extends {
  schema: keyof DatabaseWithoutInternals
}
  ? DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"][TableName] extends {
      Insert: infer I
    }
    ? I
    : never
  : DefaultSchemaTableNameOrOptions extends keyof DefaultSchema["Tables"]
    ? DefaultSchema["Tables"][DefaultSchemaTableNameOrOptions] extends {
        Insert: infer I
      }
      ? I
      : never
    : never

export type TablesUpdate<
  DefaultSchemaTableNameOrOptions extends
    | keyof DefaultSchema["Tables"]
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"]
    : never = never,
> = DefaultSchemaTableNameOrOptions extends {
  schema: keyof DatabaseWithoutInternals
}
  ? DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"][TableName] extends {
      Update: infer U
    }
    ? U
    : never
  : DefaultSchemaTableNameOrOptions extends keyof DefaultSchema["Tables"]
    ? DefaultSchema["Tables"][DefaultSchemaTableNameOrOptions] extends {
        Update: infer U
      }
      ? U
      : never
    : never

export type Enums<
  DefaultSchemaEnumNameOrOptions extends
    | keyof DefaultSchema["Enums"]
    | { schema: keyof DatabaseWithoutInternals },
  EnumName extends DefaultSchemaEnumNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaEnumNameOrOptions["schema"]]["Enums"]
    : never = never,
> = DefaultSchemaEnumNameOrOptions extends {
  schema: keyof DatabaseWithoutInternals
}
  ? DatabaseWithoutInternals[DefaultSchemaEnumNameOrOptions["schema"]]["Enums"][EnumName]
  : DefaultSchemaEnumNameOrOptions extends keyof DefaultSchema["Enums"]
    ? DefaultSchema["Enums"][DefaultSchemaEnumNameOrOptions]
    : never

export type CompositeTypes<
  PublicCompositeTypeNameOrOptions extends
    | keyof DefaultSchema["CompositeTypes"]
    | { schema: keyof DatabaseWithoutInternals },
  CompositeTypeName extends PublicCompositeTypeNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[PublicCompositeTypeNameOrOptions["schema"]]["CompositeTypes"]
    : never = never,
> = PublicCompositeTypeNameOrOptions extends {
  schema: keyof DatabaseWithoutInternals
}
  ? DatabaseWithoutInternals[PublicCompositeTypeNameOrOptions["schema"]]["CompositeTypes"][CompositeTypeName]
  : PublicCompositeTypeNameOrOptions extends keyof DefaultSchema["CompositeTypes"]
    ? DefaultSchema["CompositeTypes"][PublicCompositeTypeNameOrOptions]
    : never

export const Constants = {
  graphql_public: {
    Enums: {},
  },
  public: {
    Enums: {},
  },
  storage: {
    Enums: {
      buckettype: ["STANDARD", "ANALYTICS", "VECTOR"],
    },
  },
} as const

