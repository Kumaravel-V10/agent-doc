# RAG Agent Tool - Architecture Diagram

## System Architecture Overview

```mermaid
graph TB
    subgraph "Frontend Layer (React + Vite)"
        UI[User Interface]
        Dashboard[Dashboard Component]
        Upload[Upload Component]
        Chat[Chat Component]
        Search[Search Component]
        Generator[Generator Component]
        
        UI --> Dashboard
        UI --> Upload
        UI --> Chat
        UI --> Search
        UI --> Generator
    end

    subgraph "API Layer (FastAPI)"
        REST[REST Endpoints]
        WS[WebSocket Streaming]
        RateLimit[Rate Limiter]
        CORS[CORS Middleware]
        
        REST --> RateLimit
        WS --> RateLimit
        RateLimit --> CORS
    end

    subgraph "Core Engine Components"
        subgraph "Document Processing Pipeline"
            DocParser[Document Parser<br/>PDF/DOCX/MD]
            Chunker[Semantic Chunker<br/>Chonkie]
            Embedder[Embedding Engine<br/>SentenceTransformer]
            
            DocParser --> Chunker
            Chunker --> Embedder
        end
        
        subgraph "RAG System"
            Retriever[Retriever<br/>Hybrid Search]
            Generator[Generator<br/>OpenAI API]
            ContextBuilder[Context Builder]
            
            Retriever --> ContextBuilder
            ContextBuilder --> Generator
        end
        
        subgraph "Agent System"
            AgentOrch[Agent Orchestrator]
            BrowserAgent[Browser Agent<br/>Playwright]
            AgentLoop[Agent Loop]
            WorkflowRunner[Workflow Runner]
            MissionBrief[Mission Brief]
            
            AgentOrch --> AgentLoop
            AgentLoop --> BrowserAgent
            WorkflowRunner --> BrowserAgent
            MissionBrief --> WorkflowRunner
        end
        
        subgraph "Specialized Tools"
            DocxWalker[DOCX Walker]
            DocxBuilder[DOCX Builder]
            ImageExtractor[Image Extractor]
            ScreenMatcher[Screen Matcher]
            UIEvidence[UI Evidence Store]
            SessionRecorder[Session Recorder]
        end
    end

    subgraph "Storage Layer"
        VectorDB[(Vector Store<br/>Qdrant)]
        BM25[(BM25 Search<br/>In-Memory)]
        DocStore[(Document Store<br/>JSON)]
        ConvStore[(Conversation Store<br/>JSON)]
        FileSystem[(File System<br/>Uploads/Docs)]
    end

    subgraph "External Services"
        OpenAI[OpenAI API<br/>GPT Models]
        Redis[Redis<br/>Background Tasks]
        PlaywrightBrowser[Playwright<br/>Browser Automation]
        HuggingFace[HuggingFace<br/>Model Hub]
    end

    subgraph "Background Processing"
        WorkerQueue[ARQ Worker Queue]
        AsyncTasks[Async Document Processing]
    end

    %% Frontend to API connections
    UI -->|HTTP/WebSocket| REST
    UI -->|HTTP/WebSocket| WS

    %% API to Engine connections
    REST --> DocParser
    REST --> Retriever
    REST --> Generator
    REST --> AgentOrch
    WS --> Generator
    WS --> AgentLoop

    %% Engine to Storage connections
    Embedder -->|Store Vectors| VectorDB
    Embedder -->|Index Text| BM25
    DocParser -->|Save Metadata| DocStore
    Chat -->|Save History| ConvStore
    Generator -->|Save History| ConvStore
    DocParser -->|Save Files| FileSystem
    UIEvidence -->|Store Screenshots| FileSystem
    SessionRecorder -->|Record Sessions| FileSystem

    %% Retriever connections
    Retriever -->|Query Vectors| VectorDB
    Retriever -->|Query Keywords| BM25

    %% External service connections
    Generator -->|API Calls| OpenAI
    Embedder -->|Download Models| HuggingFace
    BrowserAgent -->|Control Browser| PlaywrightBrowser
    REST -->|Queue Tasks| Redis
    Redis -->|Process Jobs| WorkerQueue
    WorkerQueue --> AsyncTasks
    AsyncTasks --> DocParser

    %% Specialized tool connections
    DocParser --> ImageExtractor
    DocParser --> DocxWalker
    Generator --> DocxBuilder
    BrowserAgent --> ScreenMatcher
    BrowserAgent --> UIEvidence
    BrowserAgent --> SessionRecorder

    %% Styling
    classDef frontend fill:#4A90E2,stroke:#2E5C8A,stroke-width:2px,color:#fff
    classDef api fill:#50C878,stroke:#2E7D4E,stroke-width:2px,color:#fff
    classDef engine fill:#F5A623,stroke:#C17D11,stroke-width:2px,color:#fff
    classDef storage fill:#BD10E0,stroke:#7B0B92,stroke-width:2px,color:#fff
    classDef external fill:#FF6B6B,stroke:#C92A2A,stroke-width:2px,color:#fff
    classDef worker fill:#20C997,stroke:#12886B,stroke-width:2px,color:#fff

    class UI,Dashboard,Upload,Chat,Search,Generator frontend
    class REST,WS,RateLimit,CORS api
    class DocParser,Chunker,Embedder,Retriever,Generator,ContextBuilder,AgentOrch,BrowserAgent,AgentLoop,WorkflowRunner,MissionBrief,DocxWalker,DocxBuilder,ImageExtractor,ScreenMatcher,UIEvidence,SessionRecorder engine
    class VectorDB,BM25,DocStore,ConvStore,FileSystem storage
    class OpenAI,Redis,PlaywrightBrowser,HuggingFace external
    class WorkerQueue,AsyncTasks worker
```

## Component Descriptions

### Frontend Layer
- **React + Vite SPA**: Modern single-page application with hot module replacement
- **Components**: Dashboard, Upload, Chat, Search, Generator
- **Communication**: REST API for data operations, WebSocket for streaming responses

### API Layer
- **FastAPI**: High-performance async web framework
- **REST Endpoints**: CRUD operations for documents, conversations, searches
- **WebSocket**: Real-time streaming for chat and agent responses
- **Middleware**: Rate limiting (SlowAPI), CORS support

### Core Engine Components

#### Document Processing Pipeline
1. **Document Parser**: Extracts text and metadata from PDF, DOCX, Markdown files
2. **Semantic Chunker**: Uses Chonkie library for intelligent text chunking
3. **Embedding Engine**: Generates vector embeddings using SentenceTransformer (all-MiniLM-L6-v2)

#### RAG (Retrieval-Augmented Generation) System
1. **Retriever**: Hybrid search combining vector similarity and BM25 keyword matching
2. **Context Builder**: Assembles relevant context from retrieved chunks
3. **Generator**: Uses OpenAI GPT models to generate responses with context

#### Agent System
1. **Agent Orchestrator**: Coordinates multi-step agent workflows
2. **Browser Agent**: Automates web interactions using Playwright
3. **Agent Loop**: Manages iterative task execution
4. **Workflow Runner**: Executes predefined workflows
5. **Mission Brief**: Defines agent objectives and constraints

#### Specialized Tools
- **DOCX Walker/Builder**: Navigate and create Word documents
- **Image Extractor**: Extracts images from documents
- **Screen Matcher**: Matches UI elements in screenshots
- **UI Evidence Store**: Stores screenshots and UI interaction data
- **Session Recorder**: Records agent interaction sessions

### Storage Layer
- **Qdrant Vector Store**: High-performance vector database for similarity search
- **BM25 Search**: In-memory keyword-based search index
- **Document Store**: JSON-based metadata persistence
- **Conversation Store**: JSON-based chat history persistence
- **File System**: Uploaded documents, generated files, screenshots

### External Services
- **OpenAI API**: GPT models for text generation
- **Redis**: Task queue for background processing (ARQ)
- **Playwright**: Headless browser automation
- **HuggingFace**: Model hub for downloading embeddings

### Background Processing
- **ARQ Worker Queue**: Asynchronous task processing
- **Async Document Processing**: Non-blocking document upload and indexing

## Data Flow

### 1. Document Upload Flow
```
User Upload → API → Document Parser → Chunker → Embedding Engine → Vector Store + BM25 Index
                                                                   → Document Store (metadata)
```

### 2. Search/Retrieval Flow
```
User Query → API → Retriever → [Vector Store + BM25 Search] → Context Builder → Response
```

### 3. Chat Flow
```
User Message → API → Retriever → Context Builder → Generator (OpenAI) → Response
                                                                        → Conversation Store
```

### 4. Agent Workflow Flow
```
User Command → API → Agent Orchestrator → Agent Loop → Browser Agent (Playwright) → UI Evidence
                                                                                   → Session Recorder
```

## Technology Stack

### Frontend
- **Framework**: React 18.2
- **Build Tool**: Vite 5.0
- **UI Components**: Framer Motion, Lucide React
- **Markdown**: react-markdown, remark-gfm

### Backend
- **Framework**: FastAPI 0.111+
- **Server**: Uvicorn with async support
- **WebSocket**: Built-in FastAPI WebSocket support

### AI/ML
- **Embeddings**: sentence-transformers 3.0+ (all-MiniLM-L6-v2)
- **Vector DB**: Qdrant 1.9+
- **Search**: rank-bm25 0.2+
- **Chunking**: chonkie 0.1+
- **LLM**: OpenAI GPT (via API)

### Document Processing
- **PDF**: PyPDF2, pdfplumber
- **DOCX**: python-docx
- **Markdown**: markdown library

### Automation
- **Browser**: Playwright 1.40+
- **Queue**: ARQ 0.25+ (async task queue)
- **Cache/Queue Backend**: Redis 5.0+

### Development
- **Python**: 3.13+
- **Node.js**: Latest LTS
- **Package Management**: pip, npm

## Deployment Architecture

```mermaid
graph LR
    subgraph "Client"
        Browser[Web Browser]
    end

    subgraph "Application Server"
        RunScript[run.py]
        Frontend[Vite Dev Server<br/>:5173-5174]
        Backend[Uvicorn Server<br/>:8000]
    end

    subgraph "Services"
        Redis[Redis Server<br/>:6379]
        Qdrant[Qdrant Server<br/>:6333]
    end

    subgraph "External"
        OpenAI[OpenAI API]
        HF[HuggingFace]
    end

    Browser -->|HTTP| Frontend
    Browser -->|HTTP/WS| Backend
    Backend --> Redis
    Backend --> Qdrant
    Backend --> OpenAI
    Backend --> HF
    RunScript -.-> Frontend
    RunScript -.-> Backend

    classDef client fill:#4A90E2,stroke:#2E5C8A,stroke-width:2px,color:#fff
    classDef app fill:#50C878,stroke:#2E7D4E,stroke-width:2px,color:#fff
    classDef service fill:#BD10E0,stroke:#7B0B92,stroke-width:2px,color:#fff
    classDef external fill:#FF6B6B,stroke:#C92A2A,stroke-width:2px,color:#fff

    class Browser client
    class RunScript,Frontend,Backend app
    class Redis,Qdrant service
    class OpenAI,HF external
```

## Key Features

### 1. Hybrid Search
- Combines semantic (vector) and keyword (BM25) search
- Configurable ranking strategies (semantic, keyword, or hybrid)
- Optimized for accuracy and speed

### 2. Streaming Responses
- WebSocket-based streaming for real-time chat
- Chunk-by-chunk token streaming from OpenAI
- Low latency user experience

### 3. Document Intelligence
- Multi-format support (PDF, DOCX, MD)
- Semantic chunking for better context preservation
- Image extraction and metadata preservation

### 4. Agent Automation
- Browser-based workflow automation
- UI element matching and interaction
- Session recording for reproducibility

### 5. Scalability
- Async/await throughout the stack
- Background task processing via Redis/ARQ
- Efficient vector search with Qdrant

## Security Considerations

- **Rate Limiting**: SlowAPI middleware prevents abuse
- **CORS**: Configured for cross-origin requests
- **API Keys**: Environment-based OpenAI API key management
- **File Upload**: Size and type validation
- **Input Sanitization**: Protection against injection attacks

## Development Workflow

1. **Start Services**: `python run.py` (starts both frontend and backend)
2. **Access Frontend**: http://localhost:5173-5174
3. **Access API Docs**: http://localhost:8000/docs
4. **Hot Reload**: Both frontend (Vite) and backend (Uvicorn) support auto-reload
5. **Testing**: Individual component testing with pytest/jest

## Future Enhancements

- [ ] User authentication and authorization
- [ ] Multi-tenancy support
- [ ] Advanced document versioning
- [ ] Custom model fine-tuning
- [ ] Distributed vector storage
- [ ] Kubernetes deployment
- [ ] GraphQL API
- [ ] Real-time collaboration features
