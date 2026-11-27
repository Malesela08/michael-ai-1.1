"""
Pytest configuration with comprehensive mocking for network-isolated environments.
Allows tests to run without fastapi, pydantic, uvicorn when PyPI is unavailable.
"""
import sys
import types
import datetime
from unittest.mock import MagicMock, Mock

# Create lightweight mocks for unavailable packages
def create_pydantic_mock():
    """Create a Pydantic v2 compatible mock"""
    pydantic = types.ModuleType('pydantic')
    
    class BaseModel:
        def __init__(self, **kwargs):
            # Parse datetime strings to datetime objects
            for k, v in kwargs.items():
                if k == 'timestamp' and isinstance(v, str):
                    try:
                        v = datetime.datetime.fromisoformat(v.replace('Z', '+00:00'))
                    except (ValueError, AttributeError):
                        pass
                setattr(self, k, v)
        
        def dict(self, **kwargs):
            return {k: v for k, v in self.__dict__.items() if not k.startswith('_')}
        
        def json(self, **kwargs):
            import json
            return json.dumps(self.dict())
    
    class Field:
        def __init__(self, default=None, **kwargs):
            self.default = default
            self.kwargs = kwargs
        
        def __repr__(self):
            return f"Field({self.default})"
    
    class ConfigDict(dict):
        pass
    
    pydantic.BaseModel = BaseModel
    pydantic.Field = Field
    pydantic.ConfigDict = ConfigDict
    pydantic.ValidationError = ValueError
    pydantic.constr = str
    pydantic.conint = int
    
    return pydantic

def create_fastapi_mock():
    """Create a FastAPI mock"""
    fastapi = types.ModuleType('fastapi')
    starlette = types.ModuleType('starlette')
    starlette_responses = types.ModuleType('starlette.responses')
    
    class HTTPException(Exception):
        def __init__(self, status_code=400, detail=""):
            self.status_code = status_code
            self.detail = detail
            super().__init__(detail)
    
    class FastAPI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.routes = []
        
        def get(self, path, **kwargs):
            def decorator(f):
                self.routes.append(('GET', path, f))
                return f
            return decorator
        
        def post(self, path, **kwargs):
            def decorator(f):
                self.routes.append(('POST', path, f))
                return f
            return decorator
        
        def put(self, path, **kwargs):
            def decorator(f):
                self.routes.append(('PUT', path, f))
                return f
            return decorator
        
        def delete(self, path, **kwargs):
            def decorator(f):
                self.routes.append(('DELETE', path, f))
                return f
            return decorator
    
    fastapi.FastAPI = FastAPI
    fastapi.HTTPException = HTTPException
    starlette.responses = starlette_responses
    starlette_responses.JSONResponse = dict
    
    return fastapi, starlette

# Install mocks into sys.modules BEFORE any test imports
sys.modules['pydantic'] = create_pydantic_mock()
fastapi_mock, starlette_mock = create_fastapi_mock()
sys.modules['fastapi'] = fastapi_mock
sys.modules['starlette'] = starlette_mock
sys.modules['starlette.responses'] = starlette_mock.responses
sys.modules['uvicorn'] = MagicMock()

print("[conftest] Pydantic, FastAPI, and Starlette mocked for offline testing")
